"""Of an imported scene's lines, which the players hear, and when. #2438, #2353.

The page is written for the person running the game. What somebody would say, how they are
to be played and what happens later stand on it side by side, in one voice, so patterns
cannot tell them apart. A model reads each line for what it is. Nothing is put in new
words, and what is taken out is listed in `_held`.
"""
from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from . import llm

SORT = """\
You help run a fantasy adventure. The heroes are talking with one person. Below are numbered sentences from the notes of the person running the game. They are written in the book's own voice, never in the person's. For each one, decide what it is.

say     something the heroes could learn by talking to this person: how things are in a place, what has happened, what was seen or found, the past of somebody they know, their own past, news, a request, an offer, a price, a warning. Their own spoken words are always this
note    how to run the scene: how the person looks, acts, feels or fights, what they do next, what they ask or do if the heroes do this or that, what the heroes may do, a title, numbers of the game
hide    something they would keep from the heroes: a crime of theirs, a lie they are telling, who they really work for, a trap

Reply with only JSON: {"sorts": [{"line": the number, "is": "say", "note" or "hide"}]}, with every line once, in order"""  # noqa: E501

ARRIVE = """\
You help run a fantasy adventure. The heroes have just come to a place. Below are numbered sentences that would be read out to the players at that moment. Some of them were put there by mistake. For each one, decide what it is.

now     what the heroes see, hear, smell or feel as they arrive, what is said to them or near them at that moment, how they came here, or what everybody knows about the place
later   what somebody is going to do, what happens after the heroes have done something, or an answer to something the heroes have not asked yet
secret  what the heroes cannot know by looking: a plan, a trap, a spell nobody saw, who somebody really is, why something really happens
note    advice to the person running the game, or its rules

Reply with only JSON: {"sorts": [{"line": the number, "is": "now", "later", "secret" or "note"}]}, with every line once, in order"""  # noqa: E501

#: The first answer about an arrival takes out twice as many good lines as bad ones. So each
#: line it would take out is asked about once more by itself, and both have to agree.
THERE = """\
You help run a fantasy adventure. The heroes have just come to a place, and a text about it is read out to the players. Below is that text, and one sentence of it. Could the heroes know what the sentence says just by standing there, seeing and hearing?

yes  it shows or tells what is there or what happens before their eyes, somebody says it aloud, or it is known to everybody
no   it says what somebody plans, hopes or has done out of sight, what is hidden, who somebody secretly is, what will happen later, or it speaks to the person running the game

Reply with only JSON: {"answer": "yes" or "no"}"""  # noqa: E501

#: And so for a note, before it is taken from somebody: one look loses a good line in six.
TALK = """\
You help run a fantasy adventure. The heroes are talking with somebody. Below is one sentence from the book, written in the book's own voice. Could the heroes learn what it says from this person, in a talk?

yes  it is a fact, an opinion or a worry this person has, something about themselves or others they could speak of, how things are where they live, a request, an offer, or their own words
no   it says how they look, stand, move or fight, what they do or say if the heroes do something, what the heroes do or may do, or it speaks to the person running the game

Reply with only JSON: {"answer": "yes" or "no"}"""  # noqa: E501

#: `(which question, the text it is asked about, how many lines) -> a word for each line`.
Ask = Callable[[str, str, int], "list[str] | None"]

_KINDS = {"say": ("say", "note", "hide"), "now": ("now", "later", "secret", "note")}


_YES = {"type": "object", "required": ["answer"], "properties": {
    "answer": {"enum": ["yes", "no"]}}}


def _schema(kinds: Sequence[str], n: int) -> dict[str, Any]:
    one = {"type": "object", "required": ["line", "is"], "properties": {
        "line": {"type": "integer"}, "is": {"enum": list(kinds)}}}
    return {"type": "object", "required": ["sorts"], "properties": {
        "sorts": {"type": "array", "minItems": n, "maxItems": n, "items": one}}}


def reader(role: llm.Role) -> Ask:
    """What the model says each line is, or `None` when it doesn't answer."""
    from . import llm

    def ask(which: str, body: str, n: int) -> list[str] | None:
        try:
            if one := {"there": THERE, "talk": TALK}.get(which):
                return [llm.structured(role, [
                    {"role": "system", "content": one},
                    {"role": "user", "content": body}], _YES, tag="hearing").get(
                        "answer", "yes")]
            got = llm.structured(role, [
                {"role": "system", "content": SORT if which == "say" else ARRIVE},
                {"role": "user", "content": body}], _schema(_KINDS[which], n), tag="hearing")
        except llm.NoModel:
            return None
        said = {x["line"]: x["is"] for x in got.get("sorts", ())}
        # A line it left out stays where the page put it.
        return [said.get(i, which) for i in range(1, n + 1)]

    return ask


def _numbered(lines: Sequence[str]) -> str:
    return "\n".join(f"{n}. {x}" for n, x in enumerate(lines, 1))


def _of(person: dict[str, Any], ask: Ask) -> tuple[dict[str, Any], list[str]]:
    """One person with only what they would say, and what was taken from them."""
    lines = list(person.get("knows", ()))
    kinds = ask("say", f"THE PERSON: {person['name']}\n\n{_numbered(lines)}",
                len(lines)) if lines else None
    if kinds is None:
        return person, []
    # What the page prints as their words they say, unless it is a thing they keep back.
    sorted_ = [(x, "say" if is_ == "note" and (x[0] in "\"\u201c" or ask(
        "talk", f"THE PERSON: {person['name']}\n\nTHE SENTENCE: {x}", 1) == ["yes"]) else is_)
               for x, is_ in zip(lines, kinds, strict=True)]
    out = {k: v for k, v in person.items() if k not in ("knows", "hides")}
    if knows := [x for x, is_ in sorted_ if is_ == "say"]:
        out["knows"] = knows
    if hides := [*person.get("hides", ()), *(x for x, is_ in sorted_ if is_ == "hide")]:
        out["hides"] = hides
    return out, [x for x, is_ in sorted_ if is_ == "note"]


def _whole(parts: list[str]) -> list[str]:
    """The sentences, each piece that is none put to the one before."""
    out: list[str] = []
    for x in parts:
        if out and (x[0].islower() or not re.search(r"\w", x)):
            out[-1] += f" {x}"
        else:
            out.append(x)
    return out


def _speeches(lines: Sequence[str]) -> list[list[int]]:
    """The lines by number, those of one speech together."""
    out: list[list[int]] = []
    inside = False
    for n, line in enumerate(lines):
        if inside:
            out[-1].append(n)
        else:
            out.append([n])
        for mark in re.findall(r"[\"\u201c\u201d]", line):
            inside = {"\u201c": True, "\u201d": False}.get(mark, not inside)
    return out


def _arriving(sets: str, ask: Ask) -> tuple[str, list[str]]:
    """What is read out on arriving, and what of it was no part of that."""
    blocks = [[x for x in re.split(r"(?<=[.!?])\s+|(?<=[.!?][\"\u201d\u2019])\s+", b) if x]
              for b in sets.split("\n\n")]
    # ". . . and then": the dots are no sentence.
    blocks = [_whole(b) for b in blocks]
    lines = [x for b in blocks for x in b]
    kinds = ask("now", _numbered(lines), len(lines)) if len(lines) > 1 else None
    if kinds is None or "now" not in kinds:
        return sets, []
    kinds = [is_ if is_ == "now" or ask(
        "there", f"THE TEXT:\n{sets}\n\nTHE SENTENCE: {x}", 1) == ["no"] else "now"
        for x, is_ in zip(lines, kinds, strict=True)]
    # Half a speech is worse than one that says a little too much.
    now = {n for one in _speeches(lines) if any(kinds[n] == "now" for n in one) for n in one}
    each = iter(range(len(lines)))
    kept = [" ".join(x for x in b if next(each) in now) for b in blocks]
    return "\n\n".join(b for b in kept if b), [
        x for n, x in enumerate(lines) if n not in now]


def put_right(raw: dict[str, Any], ask: Ask,
              say: Callable[[str], None] = print) -> dict[str, Any]:
    """The same adventure, with only what they would hear in the players' half."""
    scenes = []
    for scene in raw["scenes"]:
        scene = dict(scene)
        held: list[str] = []
        if scene.get("sets"):
            scene["sets"], out = _arriving(scene["sets"], ask)
            held += out
        if people := scene.get("npcs"):
            done = [_of(p, ask) for p in people]
            scene["npcs"] = [p for p, _ in done]
            held += [x for _, out in done for x in out]
            told = {(p["name"], x) for p, _ in done for x in p.get("knows", ())}
            if "to_tell" in scene:
                scene["to_tell"] = [t for t in scene["to_tell"] if tuple(t) in told]
                if not scene["to_tell"]:
                    del scene["to_tell"]
        if held:
            scene["_held"] = held
            say(f"{scene['id']}: {len(held)} lines are the DM's")
        scenes.append(scene)
    return raw | {"scenes": scenes}


#: A quote mark, and whether it opens a speech: nothing before it, or a space.
_MARK = re.compile(r'(?P<opens>(?<![^\s(\u2014])["\u201c](?=\S))|["\u201c\u201d]')


def quoted(lines: Sequence[str]) -> list[str]:
    """Each line with the quote marks it lost when a speech was cut into sentences. #2585.

    A line with none, between one that opens and one that closes, is part of the speech too.
    """
    out, begun = [], None
    for n, line in enumerate(lines):
        opens = [bool(m["opens"]) for m in _MARK.finditer(line)]
        if opens and not opens[0]:
            line = f'"{line}'
            if begun is not None:
                out[begun:] = [f'"{x}"' if i else x for i, x in enumerate(out[begun:])]
        if opens:
            begun = None
        if opens and opens[-1]:
            line, begun = f'{line}"', n
        out.append(line)
    return out


def speeches(raw: dict[str, Any]) -> dict[str, Any]:
    """The adventure with every speech somebody makes in its quote marks. #2585."""
    for scene in raw["scenes"]:
        now: dict[tuple[str, str], str] = {}
        for person in scene.get("npcs", ()):
            for key in ("knows", "hides"):
                if was := person.get(key):
                    person[key] = quoted(was)
                    now |= {(person["name"], a): b for a, b in zip(was, person[key], strict=True)}
        if "to_tell" in scene:
            scene["to_tell"] = [[who, now.get((who, x), x)] for who, x in scene["to_tell"]]
    return raw
