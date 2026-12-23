#!/usr/bin/env python
"""Re-run the DM's own call over logged beats, so a prompt can be iterated.

    uv run scripts/rebeat.py --log logs/review/arm-7bN.campaign.jsonl --tries 1
    uv run scripts/rebeat.py --log ... --tries 3 --json logs/review/p0.json

**Not a gate and not a playthrough.** It exists because a prompt cannot be
iterated against a 17-minute arm, and because every arm-to-arm comparison
this project has taken was soft for the same reason: **the arms diverge by
construction.** The DM's reply becomes the next beat's `situation`, so a
changed prompt changes what the companions declare and what the matcher
resolves -- two arms at one seed supplied 11 facts and 20. Pinning the seed
pins the dice, not the conversation.

This pins the **inputs** instead. Every beat is replayed from the log with
the history the original run had, so two prompts are asked the same
questions and the only thing that differs is the prompt.

## What it does not reconstruct, and why that is the honest trade

**Each beat is replayed against the ORIGINAL history, not against this
run's own earlier replies.** So a scene of four beats is four independent
questions here, where in play it is a conversation that builds. That makes
this a controlled measurement of *one call* and **not** evidence about a
playthrough:

* a prompt that improves every beat in isolation can still drift over a
  scene, and nothing here would see it;
* `story/NOTES.md` is explicit that a history-free replay is not an
  identical-input replay, because `react` reads `playing.recent()` -- so
  the history is rebuilt from the log rather than left empty, which is as
  close as a fixed-input replay can get.

**So a win here is a lead, and a whole arm is the confirmation.**
`measure-a-model` allows this shape for *a quality that varies* -- which
coverage is -- and refuses it for a fault that is rare, which `secrets` is.
Read the rare counts off an arm, never off this.

## The prompt is assembled by production code

`Director.react` builds it. This rebuilds the **inputs** -- `Playing`, the
`Scene` out of the module, `Intent`, `Ruling`, `Recalled` -- and hands them
over. Nothing here formats a prompt, deliberately: `story/CLAUDE.md`
records a reflow of word-for-word identical text flipping this model 5 of
5, so a harness that re-assembled the prompt would be measuring a different
prompt that reads the same.

`--validate` is what proves the reconstruction, and it runs before any
arm: the assembled prompt must carry every fact the log records for that
beat, the scene's own text, and each intent. A probe that stages its inputs
wrong reads as a broken model, which is this component's commonest way to
waste a day.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from pathlib import Path
from typing import TYPE_CHECKING

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import beats as beats_mod

# Real types for the annotations below without importing the story
# layer at module level -- a mypy-style suppression does nothing here
# (#883) and a bare `object` erases the type instead.
if TYPE_CHECKING:
    from combat_engine.story.llm import Role

ROOT = Path(__file__).resolve().parent.parent

#: Exit code for "ran and could see nothing", as `audit.py` defines it.
NOTHING_IN_SCOPE = 3

def _rulings(raw: list[dict]) -> list:
    """`Ruling`s from a logged beat.

    **`roll` is rebuilt, and leaving it `None` was the fidelity bug that
    made this harness useless.** The first draft argued that rebuilding it
    "would hand `react` arithmetic it must not see" -- which is wrong, and
    backwards: `react` turns the total into a **word** from `MARGINS` and
    the arithmetic never reaches the prompt. That is the design, not a leak.

    Leaving it `None` dropped the margin off every fact. Caught by capturing
    a real prompt and diffing:

        REAL    - nobody here has been in the keep long ... (clearly)
        REPLAY  - nobody here has been in the keep long ...

    and the prompt's own instruction -- *"a word in brackets is how narrowly
    it went ... never print the bracketed word itself"* -- was then dangling
    over facts with no brackets at all. The replay scored `covered` 31% over
    45 judgements where the arm it replays scored 67%, and 45 judgements
    could not diagnose it. One captured prompt could.

    A real `CheckResult`, not a stand-in: `react` reads `roll.total` for the
    margin and `Ruling.__str__` reads `roll.natural`, and the log carries
    both. `bonus` is the one field the log cannot give back -- it is
    `total - natural` only when nothing else modified the roll -- so it is
    left at its default rather than guessed, and nothing on this path reads
    it.
    """
    from combat_engine.engine.skills import CheckResult
    from combat_engine.story.beat import Ruling

    out = []
    for r in raw:
        total = int(r.get("total", 0) or 0)
        natural = int(r.get("d20", 0) or 0)
        out.append(Ruling(
            slot=int(r.get("slot", 0) or 0),
            name=str(r.get("who", "")),
            affordance=str(r.get("attempts", "none")),
            skill=str(r.get("skill", "")),
            dc=int(r.get("dc", 0) or 0),
            won=bool(r.get("won")),
            fact=str(r.get("fact", "")),
            # Only when it was actually rolled: `react` gates the margin on
            # `r.rolled and r.dc`, and a fact that nobody rolled for has no
            # margin to state.
            roll=CheckResult(skill=str(r.get("skill", "")), natural=natural,
                             total=total, dc=int(r.get("dc", 0) or 0),
                             success=bool(r.get("won")))
            if total or natural else None,
        ))
    return out


def _intents(raw: list[dict]) -> list:
    from combat_engine.story.beat import Intent

    return [Intent(slot=int(i.get("slot", 0) or 0), name=str(i.get("who", "")),
                   speech=str(i.get("speech", "")),
                   doing=str(i.get("doing", "")),
                   played=bool(i.get("played")))
            for i in raw]


def _recalled(raw: list[dict]) -> list:
    """`Recalled`s from a logged beat.

    `knew` is logged as a list of names and the field is pairs, so the slot
    is unrecoverable and is filled with 0. Only the **name** reaches the
    prompt (`"- <name> knows: <fact>"`), so nothing the DM sees is lost.
    """
    from combat_engine.story.beat import Recalled

    out = []
    for r in raw:
        who = [str(n) for n in r.get("knew", ())]
        out.append(Recalled(
            fact=str(r.get("fact", "")),
            skill=str(r.get("skill", "")),
            dc=int(r.get("dc", 0) or 0),
            knew=[(0, n) for n in who],
            mine=bool(r.get("mine")),
        ))
    return out


class _Told:
    """A logged `Standing`, which only ever reaches the prompt as a string.

    `react` writes `f"  {st}"` and reads no field, so the rendered line is
    the whole of what the model saw. Reconstructing the real object would
    mean re-deriving a graph lookup that already happened.
    """

    __slots__ = ("line",)

    def __init__(self, line: str) -> None:
        self.line = line

    def __str__(self) -> str:
        return self.line


def staged(log: Path, module: Path) -> list[dict]:
    """Every logged beat, with the inputs `react` needs rebuilt around it.

    The history is each scene's **earlier** beats, carrying their original
    reactions -- `react` reads `playing.recent()`, so a beat replayed with
    an empty history is a different question from the one that was asked.
    """
    from combat_engine.story import module as module_mod
    from combat_engine.story.beat import Beat, Playing

    loaded = module_mod.load(str(module))
    # Module.scenes is already a dict keyed by scene id.
    scenes = loaded.scenes
    rows = [json.loads(line) for line in log.read_text().splitlines()
            if line.strip()]
    out: list[dict] = []
    for which, row in enumerate(rows):
        scene = scenes.get(str(row.get("scene", "")))
        if scene is None or not row.get("beats"):
            continue
        history: list = []
        # **`learnt` accumulates BEFORE `react` and includes this beat's
        # own.** `one_beat` does `playing.learnt += [won facts]` and
        # `+= [opened recalls]` and only then calls `react`, so a won fact
        # reaches the prompt **twice** -- once under `WHAT IS NOW TRUE` and
        # again under `What the party has worked out`.
        #
        # The first draft of this harness left `learnt` empty, so every
        # fact was stated once instead of twice. `--validate` passed, because
        # the fact *was* in the prompt; the replay scored `covered` 3 of 15
        # where the arm it replayed scored 10 of 15 on the same beats. A
        # 47-point gap from one missing block, and the check could not see it
        # because it asked whether a fact was present rather than whether the
        # prompt was complete.
        learnt: list[str] = []
        for raw in row["beats"]:
            said = str(raw.get("reaction", ""))
            intents = _intents(raw.get("intents") or [])
            rulings = _rulings(raw.get("rulings") or [])
            recalled = _recalled(raw.get("recalled") or [])
            standing = [_Told(str(x)) for x in (raw.get("standing") or [])]
            learnt += [r.fact for r in rulings if r.won and r.fact]
            learnt += [r.fact for r in recalled if r.knew and r.fact]
            playing = Playing(scene=scene, beats=list(history),
                              learnt=list(learnt))
            out.append({
                "scene": scene.id,
                "beat": int(raw.get("beat", 0) or 0),
                # **The raw log beat, kept so `beats.score` can be CALLED
                # rather than reimplemented.** That function wants log-shaped
                # rows; the only thing an arm changes is the reaction, so a
                # row rebuilt from `raw` with the new reply substituted is
                # the same input the live instrument scores. Reimplementing
                # the counts here would let the two drift, and `#1778` was
                # filed because this harness scored the metric an arm
                # optimises and none of the constraints.
                "raw": raw,
                "party": str(row.get("party", "")),
                # **The LOG ROW this came from, not just the scene.** A
                # revisited scene is two rows with two party lines, and
                # `beats.score` iterates rows: grouping the rebuild by
                # scene id instead merged them under the first row's
                # roster and moved every later beat's offset. Measured
                # against the live instrument on identical input, that
                # cost `ghosts` 48 -> 24, `secrets` 463 -> 54 chances and
                # `idle_named` one spurious extra. Group by `row`.
                "row": which,
                "playing": playing,
                "intents": intents,
                "rulings": rulings,
                "recalled": recalled,
                "standing": standing,
                "was": said,
                # Only what `react` shows: a recalled fact reaches the
                # prompt when somebody knew it and it is not the player's
                # own, which is printed to them directly. Counting the rest
                # asks the DM about facts it never saw.
                "facts": [r.fact for r in rulings if r.fact]
                + [r.fact for r in recalled
                   if r.fact and r.knew and not r.mine],
            })
            history.append(Beat(
                n=int(raw.get("beat", 0) or 0),
                situation=str(raw.get("situation", "")),
                intents=intents, rulings=rulings, reaction=said,
                recalled=recalled,
            ))
    return out


def validate(staged_beats: list[dict]) -> int:
    """Does the rebuilt input produce a prompt carrying what it should?

    **Before any arm.** Three questions, each the smallest thing that must
    hold for a reply to be worth scoring: the prompt carries every fact the
    log recorded, it carries the scene's own text, and it carries each
    declared intent. A probe that stages its inputs wrong reads as a broken
    model.
    """
    from combat_engine.story import beat as beat_mod
    from combat_engine.story import llm

    asked: list[str] = []
    was_chat, was_stream = llm.chat, llm.stream

    def tap(role, messages, schema=None, **_):  # noqa: ANN001, ANN003, ANN202
        del role, schema
        asked.append("\n\n".join(m["content"] for m in messages))
        return ""

    # ty: ignore[invalid-assignment] -- a wiretap is a different
    # signature by construction; `drivers.py` swaps the same pair.
    llm.chat = tap  # ty: ignore[invalid-assignment]
    llm.stream = lambda role, messages, on=None: tap(role, messages)  # ty: ignore[invalid-assignment]
    try:
        bad = 0
        checked = 0
        for item in staged_beats:
            asked.clear()
            director = beat_mod.Director(roles=llm.ROLES)
            director.react(item["playing"], item["intents"], item["rulings"],
                           item["recalled"], item["standing"])
            if not asked:
                print(f"  {item['scene']} beat {item['beat']}: no prompt was "
                      f"built at all")
                bad += 1
                continue
            prompt = asked[-1]
            checked += 1
            for fact in item["facts"]:
                if fact and fact not in prompt:
                    print(f"  {item['scene']} beat {item['beat']}: a logged "
                          f"fact is not in the prompt: {fact[:60]}")
                    bad += 1
            for intent in item["intents"]:
                # The player's sentence is kept out of the DM's prompt on
                # purpose, so what must be there is that they acted.
                said = ((intent.speech or intent.doing) if intent.played
                        else f"{intent.name}: ")
                if said and said not in prompt:
                    print(f"  {item['scene']} beat {item['beat']}: an intent "
                          f"is not in the prompt: {said[:60]}")
                    bad += 1
            # **A rolled fact must carry its margin**, and this assertion is
            # here because its absence is what made the first version of
            # this harness useless. Asking only whether a fact is *present*
            # passed 18 of 18 while every fact was missing the bracketed
            # word `react` derives from the roll -- a check that confirmed
            # the thing it was not looking at.
            for ruling in item["rulings"]:
                if not (ruling.fact and ruling.rolled and ruling.dc):
                    continue
                if not any(said and said in prompt
                           for said in beat_mod.MARGIN_SAID.values()):
                    print(f"  {item['scene']} beat {item['beat']}: a rolled "
                          f"fact carries no margin word, so `roll` is not "
                          f"being rebuilt: {ruling.fact[:50]}")
                    bad += 1
                break
    finally:
        llm.chat, llm.stream = was_chat, was_stream
    print(f"{checked} beat(s) staged, {bad} problem(s)")
    return 1 if bad or not checked else 0


def run(staged_beats: list[dict], tries: int, role_name: str,
        cap: int = 0, prompt: str = "", call: str = "react",
        actors: dict | None = None) -> dict:
    """Ask the real DM role each staged beat `tries` times.

    `cap` overrides `max_tokens` and `prompt` replaces `beat._DM`, which are
    the two levers an arm cannot vary without editing the tree.

    **A candidate prompt is read from a file here and must ship as a
    literal.** `story/CLAUDE.md` requires a measured prompt to be a verbatim
    literal, never assembled -- that rule is about what *runs*, and a file
    is how a candidate gets measured before it earns a place in the module.
    The file's bytes are used exactly as read, so what wins here is what
    gets pasted in.
    """
    from combat_engine.story import beat as beat_mod
    from combat_engine.story import llm

    role = llm.ROLES[role_name]
    if cap:
        role = llm.Role(model=role.model, base_url=role.base_url,
                        temperature=role.temperature, num_ctx=role.num_ctx,
                        seed=role.seed, max_tokens=cap, timeout=role.timeout)
    why = llm.reachable(role)
    if why:
        print(f"SKIP: {why.splitlines()[0]}")
        return {}
    said: list[dict] = []
    was_prompt = beat_mod._DM
    if prompt:
        beat_mod._DM = prompt  # ty: ignore[invalid-assignment]
    try:
        if call == "declare":
            said = _declare(staged_beats, tries, role, beat_mod, llm,
                            actors or {}, said)
        else:
            said = _ask(staged_beats, tries, role, beat_mod, llm, said)
    finally:
        beat_mod._DM = was_prompt  # ty: ignore[invalid-assignment]
    return {"role": role_name, "model": role.model, "tries": tries,
            "call": call,
            "max_tokens": role.max_tokens, "replies": said}


def _ask(staged_beats: list[dict], tries: int, role, beat_mod, llm,  # noqa: ANN001
         said: list[dict]) -> list[dict]:
    """The loop itself, so the prompt swap above has a `finally` around it."""
    for at, item in enumerate(staged_beats):
        for attempt in range(tries):
            director = beat_mod.Director(roles={**llm.ROLES, "dm": role})
            try:
                out = director.react(item["playing"], item["intents"],
                                     item["rulings"], item["recalled"],
                                     item["standing"])
            except llm.NoModel as exc:
                print(f"  {item['scene']} beat {item['beat']}: {exc}")
                continue
            said.append({"scene": item["scene"], "beat": item["beat"],
                         "try": attempt, "facts": item["facts"],
                         "at": at, "reaction": out})
    return said


#: Which counts an arm can actually MOVE, by the call it replays. `#1779`.
#:
#: **A count a replay cannot move is a constant describing the original
#: log, and printing it unmarked in an arm's table invites reading it as
#: evidence about the thing under test.** Measured: a `react` arm scored
#: `spoke_for_another` at 12, 12, 12 over three independent tries, because
#: it reads only the companion's *logged* line, which a DM arm never
#: touches. Three identical numbers were the tell.
#:
#: `repeated_a_line` is listed for BOTH: it compares a companion's line
#: against the **previous reaction**, so a DM arm moves it through the
#: reaction and a companion arm moves it through the line.
MOVES: dict[str, frozenset[str]] = {
    "react": frozenset({"echo", "covered", "paraphrased", "ghosts",
                        "ghost_class", "idle_named", "secrets", "numbers",
                        "rewrote_player", "repeated_a_line"}),
    "declare": frozenset({"spoke_for_another", "repeated_a_line",
                          "decided_the_outcome"}),
}


def actors_from(save: Path | None) -> dict[int, object]:
    """The party as `declare` needs them, keyed by slot. `#1779`.

    **Built by `run.actors_for`, not by hand.** `declare` reads `name`,
    `cls`, `voice`, `wants` and `sheet` off the `Actor`, and `sheet` is a
    rendered sentence -- so an actor assembled here from the raw save would
    be a *different prompt* that reads the same, which is the failure
    `story/CLAUDE.md` records as flipping this model 5 of 5. The save file
    is a serialised `Campaign`, so the production builder takes it
    directly.

    Empty when there is no save: `declare` would then get a default `Actor`
    with no persona, which is not the call production makes, so the caller
    refuses rather than measuring it.
    """
    if save is None or not Path(save).exists():
        return {}
    from combat_engine.story import run as run_mod
    from combat_engine.story import save as save_mod

    campaign = save_mod.from_dict(json.loads(Path(save).read_text()))
    return {a.slot: a for a in run_mod.actors_for(campaign)}


def _declare(staged_beats: list[dict], tries: int, role, beat_mod, llm,  # noqa: ANN001
             actors: dict, said: list[dict]) -> list[dict]:
    """Replay the COMPANION call, one logged companion line at a time.

    **Per intent, not per beat.** A beat may carry several companion lines
    and `beats.score` counts each as its own chance, so each is regenerated
    and scored separately.

    **Only `played` intents.** `Intent.played` is *"True for a companion the
    model plays"*; the human's typed line must come back untouched and is
    what `rewrote_player` watches.

    **Each line is regenerated against the beat's own `situation`, and the
    other intents of that beat are NOT supplied.** `story/CLAUDE.md`: *only
    the player's own line is mined* -- a companion's intent came out of the
    model about to answer it, so staging the siblings as context would feed
    the model its own output back as a thing to be consistent with. That is
    a loop, not consistency. `declare`'s production signature takes only
    `(actor, playing, situation)`, so passing them was never possible: the
    rule is enforced by the call, not by this harness remembering it.
    """
    for at, item in enumerate(staged_beats):
        situation = str(item["raw"].get("situation", ""))
        for which, intent in enumerate(item["raw"].get("intents", ()) or ()):
            if not intent.get("played"):
                continue
            actor = actors.get(int(intent.get("slot", 0) or 0))
            if actor is None:
                continue
            for attempt in range(tries):
                director = beat_mod.Director(
                    roles={**llm.ROLES, "companion": role})
                try:
                    out = director.declare(actor, item["playing"], situation)
                except llm.NoModel as exc:
                    print(f"  {item['scene']} beat {item['beat']}: {exc}")
                    continue
                said.append({"scene": item["scene"], "beat": item["beat"],
                             "try": attempt, "at": at, "intent": which,
                             "slot": int(intent.get("slot", 0) or 0),
                             "speech": out.speech, "doing": out.doing,
                             "facts": [], "reaction": ""})
    return said


def _rebuilt(item: dict, got_one: dict) -> dict:
    """One log-shaped beat with the arm's output substituted in.

    Two arms, two substitutions, and the asymmetry is the whole reason this
    is a function:

    * a **`react`** arm replaces the beat's `reaction` and leaves the
      intents alone -- which is why two of the three companion counts come
      out as constants in a DM arm, since they read only the logged line;
    * a **`declare`** arm replaces the `speech` and `doing` of each
      regenerated companion intent and leaves the `reaction` alone.

    Anything not regenerated is carried through byte for byte, so the only
    thing differing from a live scoring run is what the arm produced.
    """
    if "lines" not in got_one:
        return {**item["raw"], "reaction": str(got_one["reaction"])}
    intents = []
    for which, intent in enumerate(item["raw"].get("intents", ()) or ()):
        made = got_one["lines"].get(which)
        intents.append(intent if made is None else
                       {**intent, "speech": str(made["speech"]),
                        "doing": str(made["doing"])})
    return {**item["raw"], "intents": intents}


def per_try(got: dict, staged_beats: list[dict], log: Path,
             module: Path | None, save: Path | None) -> list[dict]:
    """Every DETERMINISTIC count `beats.py` defines, once per try. `#1778`.

    **No judge, deliberately.** `covered` and `paraphrased` are judged once
    by `score` above, over every try pooled. Passing the judge down here
    would compute them a second time by a second path -- two numbers
    describing one rule -- and it measured at **three times the judge
    calls** for the privilege, which took an arm past an hour before the
    first figure printed. So `covered` reports `0/0` in this table and is
    filtered out of it; read it from the block above.

    **This calls `beats.score`; it does not reimplement it.** Two reasons,
    and the second is why the first draft of this harness was wrong:

    * a second implementation of `idle_named` would drift from the one the
      live instrument uses, and then two numbers would describe one rule;
    * `score` is where six over-reporting bugs were found and fixed, every
      one of them about what the DM was *licensed* to say. Rewriting it
      here would reintroduce the class.

    So a staged beat keeps its `raw` log dict, and this rebuilds log-shaped
    rows with the arm's reply substituted for the logged reaction. The only
    thing that differs from a live scoring run is the text of the reply,
    which is exactly the variable under test.

    **Per try, not pooled, and that is the point.** `--tries N` asks each
    beat N times so an arm's own variance can be read, and the first version
    summed the tries before writing anything -- so a pre-registered
    stopping rule asking whether a candidate's gain sits *inside the
    control's own spread* could not be evaluated at all. N scorings of N
    independent passes give that spread directly.

    **Beat order inside a scene is load-bearing.** `score` enumerates
    `row["beats"]` and hands the index to `licensed(..., upto=at)`, so a
    beat scored at the wrong offset is judged against the wrong set of
    won affordances. `staged_beats` is already in log order and this
    preserves it.
    """
    where = module or beats_mod.module_for(log)
    if where is None or not Path(where).exists():
        return []
    raw_module = json.loads(Path(where).read_text())
    scenes = {str(sc.get("id", "")): sc for sc in raw_module.get("scenes", ())}
    save_path = save or beats_mod.save_for(log)
    saved = json.loads(Path(save_path).read_text()) if save_path else None
    cast = beats_mod.cast_of(raw_module)

    out: list[dict] = []
    for attempt in sorted({int(r["try"]) for r in got.get("replies", ())}):
        # **Collapsed per staged beat**, because `score` walks beats. For
        # a `declare` arm a beat may carry several regenerated lines, so
        # they are gathered rather than overwriting one another.
        mine: dict[int, dict] = {}
        for r in got["replies"]:
            if int(r["try"]) != attempt:
                continue
            at_ = int(r["at"])
            if "intent" in r:
                mine.setdefault(at_, {"lines": {}})["lines"][
                    int(r["intent"])] = r
            else:
                mine[at_] = r
        rows: list[dict] = []
        order: list[int] = []
        held: dict[int, dict] = {}
        for at, item in enumerate(staged_beats):
            got_one = mine.get(at)
            if got_one is None:
                continue
            key = int(item["row"])
            if key not in held:
                held[key] = {"scene": str(item["scene"]),
                             "party": item["party"], "beats": []}
                order.append(key)
            held[key]["beats"].append(_rebuilt(item, got_one))
        rows = [held[key] for key in order]
        scored = beats_mod.score(
            rows, scenes, saved,
            ordinary=beats_mod.ordinary_words(),
            classes=beats_mod.class_words(),
            judge=None, cast=cast)
        out.append({"try": attempt, "beats": scored.get("beats", 0),
                    "counts": {name: {"hits": c["hits"], "asked": c["asked"]}
                               for name, c in scored["counts"].items()}})
    return out


def score(got: dict, judge: Role | None) -> dict:
    """The counts that a fixed-input replay can carry, over the replies."""
    echoed = covered = supplied = 0
    numbers = 0
    lengths: list[int] = []
    para = 0
    for r in got.get("replies", ()):
        said = str(r["reaction"])
        if not said.strip():
            continue
        lengths.append(len(said))
        if beats_mod.ARITHMETIC.search(said):
            numbers += 1
        for fact in r["facts"]:
            if not fact:
                continue
            supplied += 1
            copied = beats_mod.quotes(fact, said)
            echoed += bool(copied)
            if judge is None:
                continue
            verdict = beats_mod.judged(judge, fact, said)
            if verdict:
                covered += 1
                if not copied:
                    para += 1
    return {"replies": len(lengths), "facts": supplied,
            "echo": echoed, "covered": covered, "paraphrased": para,
            "numbers": numbers,
            "length_median": round(statistics.median(lengths))
            if lengths else 0}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__ or "")
    ap.add_argument("--log", type=Path, required=True)
    ap.add_argument("--module", type=Path,
                    default=ROOT / "modules" / "keep" / "module.json")
    ap.add_argument("--tries", type=int, default=1,
                    help="samples per beat. The model's own spread is wide, "
                         "so 1 is a direction and 3 is a soft number")
    ap.add_argument("--role", default="dm")
    ap.add_argument("--call", default="react", choices=("react", "declare"),
                    help="which model call to replay. `react` is the DM's "
                         "reaction; `declare` is one companion's line. "
                         "**The role alone does not decide this** -- "
                         "`--role companion` with `--call react` ran the DM "
                         "prompt under companion settings for an hour and "
                         "measured nothing, so that pair is refused. #1779")
    ap.add_argument("--save", type=Path, default=None,
                    help="the campaign save, for the party roster. `ghosts` "
                         "and `idle_named` need the names and classes; "
                         "`beats.save_for` finds it from the log if omitted")
    ap.add_argument("--validate", action="store_true",
                    help="stage the beats and check the prompt carries what "
                         "the log says, without asking the model")
    ap.add_argument("--max-tokens", type=int, default=0,
                    help="override the role's cap. The shipped 200 is about "
                         "800 characters and replies cluster just under it")
    ap.add_argument("--dm-prompt", type=Path,
                    help="a candidate _DM, read verbatim from this file")
    ap.add_argument("--json", type=Path)
    args = ap.parse_args()

    if not args.log.exists():
        print(f"no such log: {args.log}")
        return NOTHING_IN_SCOPE
    staged_beats = staged(args.log, args.module)
    if not staged_beats:
        print(f"{args.log.name} holds no beat this module can stage")
        return NOTHING_IN_SCOPE
    if args.validate:
        return validate(staged_beats)

    broken = beats_mod.self_check()
    if broken:
        print("beats.py's own matching is broken, so nothing below means "
              "anything:")
        for what in broken:
            print(f"  {what}")
        return 1

    judge = beats_mod.judge_role("", "")
    from combat_engine.story import llm

    if llm.reachable(judge):
        print("no judge serving -- `covered` and `paraphrased` withheld")
        judge = None
    else:
        wrong = beats_mod.judge_controls(judge)
        if wrong:
            print("the judge failed its controls, so `covered` is withheld:")
            for what in wrong:
                print(f"  {what}")
            judge = None

    # **The role does not select the call, so the mismatch is refused.**
    # `--role companion --call react` substitutes the companion role's
    # config into the DM slot and still asks for a DM reaction: a coherent
    # measurement of nothing anybody wanted. #1779.
    if args.role == "companion" and args.call != "declare":
        print("--role companion needs --call declare: with --call react "
              "this runs the DM prompt under the companion role's settings "
              "and measures nothing. #1779")
        return NOTHING_IN_SCOPE
    if args.call == "declare" and args.role != "companion":
        print(f"--call declare needs --role companion, not {args.role!r}")
        return NOTHING_IN_SCOPE

    actors: dict = {}
    if args.call == "declare":
        actors = actors_from(args.save or beats_mod.save_for(args.log))
        if not actors:
            print("no save found, so no persona reaches `declare` -- that is "
                  "not the call production makes. Pass --save")
            return NOTHING_IN_SCOPE
        print(f"  {len(actors)} actor(s) built by run.actors_for")

    candidate = args.dm_prompt.read_text() if args.dm_prompt else ""
    if candidate:
        print(f"  candidate prompt: {args.dm_prompt} "
              f"({len(candidate)} chars)")
    got = run(staged_beats, args.tries, args.role, args.max_tokens, candidate,
              args.call, actors)
    if not got:
        return NOTHING_IN_SCOPE
    out = score(got, judge)
    print(f"{got['model']}, role {got['role']}, max_tokens "
          f"{got['max_tokens']}, {args.tries} try/beat over "
          f"{len(staged_beats)} staged beat(s)")
    # **The reaction block belongs to a `react` arm only.** A `declare` arm
    # writes no reaction, so `score` -- which walks `replies[].reaction` --
    # correctly reports `replies 0, facts 0, length 0`, and printing that
    # reads as an arm that produced nothing rather than one measured
    # elsewhere. Same fault as the unmarked constants below it.
    if args.call == "declare":
        made = sum(1 for r in got.get("replies", ()) if r.get("speech")
                   or r.get("doing"))
        print(f"  {made} companion line(s) regenerated; the reaction counts "
              f"below are the log's, not this arm's")
    else:
        print(f"  replies {out['replies']}  facts {out['facts']}")
        for name in ("echo", "covered", "paraphrased"):
            n = out[name]
            rate = f"{n / out['facts']:.0%}" if out["facts"] else "--"
            print(f"  {name:<12} {n:4d} / {out['facts']:<4d} {rate:>5}"
                  + ("  WITHHELD" if judge is None and name != "echo"
                     else ""))
        print(f"  numbers      {out['numbers']:4d} repl(ies) carried a figure")
        print(f"  length       {out['length_median']} median characters")

    # **Every other count `beats.py` defines, per try.** `#1778`: without
    # this the harness reported the one number an arm optimises and none of
    # the constraints that say the arm did not cheat to get it -- so a
    # candidate aimed at an *invention* fault could only be scored on
    # coverage, which is not the axis it moves.
    tries_out = per_try(got, staged_beats, args.log, args.module,
                        args.save)
    if tries_out:
        print(f"\nper try, over {tries_out[0]['beats']} scored beat(s) "
              f"-- the spread is the arm's own variance")
        names = [n for n in beats_mod.DEFINED
                 if any(t["counts"][n]["asked"] for t in tries_out)]
        head = "  ".join(f"t{t['try']}" for t in tries_out)
        moves = MOVES.get(args.call, frozenset())
        print(f"  {'count':<18} {head}   asked   spread")
        for name in names:
            hits = [t["counts"][name]["hits"] for t in tries_out]
            asked = tries_out[0]["counts"][name]["asked"]
            cells = "  ".join(f"{h:2d}" for h in hits)
            # **Marked, not hidden.** A constant is still worth printing --
            # it says what the original log did -- but it must not read as
            # a figure this arm produced.
            flag = "" if name in moves else "   (log, not this arm)"
            print(f"  {name:<18} {cells}   {asked:5d}   "
                  f"{max(hits) - min(hits):+d}{flag}")
        for name in names:
            if name not in moves:
                continue
            if all(t["counts"][name]["hits"] == 0 for t in tries_out):
                print(f"  {name} is 0 on every try, over "
                      f"{tries_out[0]['counts'][name]['asked']} chance(s)")

    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(
            {**out, "model": got["model"], "tries": args.tries,
             # **The per-item outcomes, so an arm can be TESTED against
             # another.** Every arm replays the same staged beats, so the
             # pairing is free -- and collapsing to totals threw it away,
             # which left a 2-point difference describable only as "inside
             # noise" rather than testable. `#1778`.
             "per_try": tries_out,
             "replies_detail": [
                 {"scene": r["scene"], "beat": r["beat"], "try": r["try"],
                  "facts": r["facts"], "reaction": r["reaction"]}
                 for r in got.get("replies", ())],
             }, indent=2) + "\n")
        print(f"\nfigures written to {args.json}")
    return 0


def _cli() -> int:
    """`main`, with a library's refusals turned into a message and a code.

    The same boundary `play.py` carries and for `#1852`'s reason: this
    calls `save.from_dict` on a file a person names, and both a missing
    file and a version this build cannot read are now ordinary exceptions
    rather than a `SystemExit` the library had no standing to raise.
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
