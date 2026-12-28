"""What of an imported page is rules, and is never read out or told. #2353.

A page mixes what the heroes see with notes on light and doors, stat blocks and the list
of who is there. Read as one text, a room opened with "Illumination: Bright light" and
somebody the heroes met "knew" the dice of their own attack.
"""
from __future__ import annotations

import difflib
import re
from typing import Any

from . import sight

#: A sentence with one of these is about the game and not about the world.
_RULES = re.compile(
    r"\b\d*d\d+ ?[+-]? ?\d*\b(?= *(?:damage|\w+ damage|$|[.,;)]))|\bat-will\b|\bper encounter\b"
    r"|\bvs\.? ?(?:AC|Fort|Ref|Will)|\bDCs? ?\d|\blevel \d|\b(?:solo|elite|minion) \w+ +XP\b"
    r"|\bopportunity (?:attack|action)|\b(?:standard|minor|move|free|immediate) action"
    r"|\b(?:passive )?(?:Perception|Stealth|Insight|Athletics|Acrobatics) (?:check|of \d)"
    r"|\b\d+ squares?\b|\bspeed \d|\bXP\b|\bhit points?\b|\bsaving throws?\b|\bbloodied\b"
    r"|\bcombat advantage\b|\bdif-? ?ficult terrain\b|\bhealing surges?\b|\bprovides? cover\b"
    r"|\binitiative\b|\bcover \(|\bminiatures?\b"
    r"|\bA (?:creature|character) (?:can|must|that|who)\b|\btactical map\b|\([A-Z]\)", re.I)
#: "Doors: ...": the head of a note on the room. What it goes on to say may be seen.
_LABEL = re.compile(r"^(?:[A-Z][a-z]+(?: (?:and |of )?[A-Za-z]+)?) ?: +(?=[A-Z])")
#: Notes that are never a thing to see: how light it is, and what may be done there.
_NOTE = re.compile(
    r"^(?:illumination|light|ceiling|treasure|tactics|setup|development|terrain)\b ?:"
    r"|^(?:all |the |these )*\w+ (?:is|are) (?:un)?locked\b|\bso (?:that )?(?:he|she|it|they) can\b"
    r"|\bcounts? as\b|\bstays? close to\b"
    r"|\b(?:this|the) (?:adventure|opening|encounter|scenario|chapter|session)\b", re.I)
#: In brackets from end to end: what the DM is told about what was just said.
_ASIDE = re.compile(r"^\W*\([^()]+\)\W*$")
#: "5 goblin cutters 3 grey oozes": who is there, as the page lists them.
_UNITS = r"(?!(?:feet|foot|and|or|to|by|miles?|yards?|years?|days?|hours?|minutes?|gp|sp)\b)"
_ROSTER = re.compile(
    rf"^(?:[A-Z][\w'\u2019 -]*, [a-z][a-z' -]* ?){{0,3}}"
    rf"(?:\d+ {_UNITS}[a-z](?:(?!you\b)[a-z' -])*(?:\([A-Z]\) ?)?)+(?=[A-Z]|you\b|$)")
#: Said of the heroes, with nobody else named yet.
_FINDS = r"(?=(?:see|notice|spot|hear|find|come|enter|arrive|reach|meet|run into)\b)"
_THEY = re.compile(r"^They " + _FINDS)
#: "As you cross the yard, they find ...": both are the party.
_YOU_THEY = re.compile(r"^((?:As|While|When|Once|After) you [^,.]*, )they " + _FINDS)
#: Cut off in the middle.
_CUT = re.compile(r"\b(?:should|and|or|the|an?|of|to|with|by|that|which|is|are)\W*$")
_TO_FIGHT = re.compile(
    r"\bto (?:\w+ (?:and|or) )?(?:attack|kill|slay|ambush|destroy|eat|prevent|stop|grab)\b"
    r".*\b(?:heroes|intruders|characters|adventurers|party|PCs|enem(?:y|ies)|them|you)\b", re.I)


def rules(sentence: str) -> bool:
    """Is this sentence about the game?"""
    return bool(_RULES.search(sentence))


def a_note(sentence: str) -> bool:
    """Is it about the game, or a note on the room that nobody sees?"""
    return rules(sentence) or bool(
        _NOTE.search(sentence) or _NOTE.search(_LABEL.sub("", sentence)))


def seen(text: str) -> str:
    """Of what a scene shows, what somebody standing there would see."""
    out = []
    for block in text.split("\n\n"):
        kept = []
        for one in re.split(r"(?<=[.!?])\s+", block.strip()):
            one = sight.to_you(_ROSTER.sub("", one)) if one else ""
            bare = _LABEL.sub("", one if out or kept else _THEY.sub("You ", one))
            bare = _YOU_THEY.sub(r"\1you ", bare)
            if bare and not (a_note(one) or _CUT.search(bare)):
                kept.append(bare)
        if kept:
            out.append(" ".join(kept))
    return "\n\n".join(out)


def _alike(one: str, others: list[str]) -> bool:
    """The same sentence, but for what a scan did to it?"""
    return any(difflib.SequenceMatcher(None, one.lower(), x.lower()).ratio() > .7
               for x in others)


def scrub(raw: dict[str, Any], say: Any = print) -> dict[str, Any]:
    """The same adventure without its rules in what is shown and told.

    Also: nobody tells what the heroes have just seen, nobody is met twice on one page,
    and whoever only wants to attack is nobody to talk with.
    """
    scenes = raw["scenes"]
    at = {s["id"]: s for s in scenes}
    for scene in scenes:
        if was := scene.get("sets"):
            scene["sets"] = seen(was)
            if scene["sets"] != was:
                say(f"{scene['name'][:40]}: {len(was) - len(scene['sets'])} letters of rules out")
    for scene in scenes:
        shown = [x for s in scenes if s.get("_pages") == scene.get("_pages")
                 for x in re.split(r"(?<=[.!?])\s+", s.get("sets") or "")]
        for who in scene.get("npcs", ()):
            for key in ("knows", "hides"):
                if key in who:
                    who[key] = [x for x in who[key] if not (
                        rules(x) or _ASIDE.search(x) or _alike(x, shown))]
                    if not who[key]:
                        del who[key]
        if "npcs" in scene:
            scene["npcs"] = [n for n in scene["npcs"]
                             if n.get("knows") or not _TO_FIGHT.search(n.get("wants") or "")]
        told = [[n, x] for n, x in scene.get("to_tell", ())
                if not (rules(x) or _ASIDE.search(x))]
        if "to_tell" in scene:
            scene["to_tell"] = told
    for scene in list(scenes):
        # Met in the scene before, and here again with the same to say.
        for nxt in [at[i] for i in scene.get("exits", ()) if i in at]:
            if (nxt["kind"] == "roleplay" and nxt.get("_pages") == scene.get("_pages")
                    and not nxt.get("affordances") and nxt.get("npcs")
                    and str(nxt.get("sets", "")).endswith(" is here.")
                    and {n["name"] for n in nxt["npcs"]}
                    <= {n["name"] for n in scene.get("npcs", ())}):
                say(f"{nxt['name']}: met already")
                _take_out(raw, nxt)
    for scene in list(scenes):
        # With nothing in `sets` a player is read the page itself, stat blocks and all.
        if scene.get("sets") or scene["kind"] == "rest":
            continue
        there = [n["name"] for n in scene.get("npcs", ())] or list(dict.fromkeys(
            f["name"] for s in (scene, at.get(f"{scene['id']}-if", {}))
            for f in s.get("foes", ())))
        if there:
            *most, last = there
            scene["sets"] = (f"{', '.join(most)} and {last} are here." if most
                             else f"{last} is here.")
        elif scene["kind"] == "roleplay" and not scene.get("affordances") and len(scenes) > 1:
            say(f"{scene['name']}: nothing to see and nobody there")
            _take_out(raw, scene)
    return raw


def _take_out(raw: dict[str, Any], gone: dict[str, Any]) -> None:
    on = gone["exits"]
    for s in raw["scenes"]:
        s["exits"] = [y for x in s.get("exits", ()) for y in (on if x == gone["id"] else (x,))]
        for a in s.get("affordances", ()):
            if a.get("leads_to") == gone["id"]:
                a["leads_to"] = on[0] if on else ""
    if raw.get("start") == gone["id"] and on:
        raw["start"] = on[0]
    raw["scenes"].remove(gone)
