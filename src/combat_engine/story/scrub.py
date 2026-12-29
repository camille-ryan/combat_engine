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

#: "(Pl/F/7/N)": who somebody is, in the shorthand of a stat block. A page may leave out
#: the second bracket.
_CODE = re.compile(r"\s*[\[(][^()\[\]]*/[^()\[\]]*/[^()\[\]]*[\])]"
                   r"|\s*[\[(][^()\[\]\s,]+/[^()\[\]\s,]+/[^()\[\]\s,]+(?=[\s,]|$)")
#: "(the PCs' guild)", in the middle of what somebody says.
_FOR_THE_DM = re.compile(r"\s*\([^()]*\b(?:N?PC|DM)[^()]*\)")
#: "... before we did. \u2014 A Watchman": whose words a page prints beside a picture.
_CREDIT = re.compile(
    r"(?<=[.!?\"\u201d])\s*[\u2014\u2013]\s*(?:[A-Z]|an? )[^.!?\"\u201d]*$")
#: Said to the one who runs the game.
_ADVICE = re.compile(
    r"\b(?:N?PC|DM)s?\b|\b(?:any|none|one|some) of you (?:are|is|has|have|belongs?)\b"
    r"|\bassume (?:that )?(?:they|you)\b|\byou can (?:deal|roll|read|use)\b|\bremember that\b"
    r"|\bcould be fun\b|\bbest thing for (?:them|you) to do\b|\bin no case\b"
    r"|\b(?:can['\u2019]t|cannot) (?:provide|offer|give) any\b|\bask specific questions\b"
    r"|^they (?:can|could|should|must|may|need to) (?:question|ask|talk to|convince|persuade"
    r"|search|try|attempt|choose|use)\b"
    r"|\bguaranteed to be\b|\bonly knows? (?:the most|just|what)\b|\bpoints? \d+[a-z]\b"
    r"|\b(?:part|portion) of the (?:adventure|chapter)\b|\bfights? (?:until|to the death)\b"
    r"|\bcovers? (?:his|her|their) retreat\b|\bwill soon (?:contact|meet|find) you\b", re.I)
#: What comes out only of somebody who has no choice.
_FORCED = re.compile(
    r"\b[Ii]f [^,]*\b(?:captured|confronted|threatened|tortured|beaten|charmed|forced|"
    r"interrogated)\b", re.I)
#: Told of a talk, a line with one of these has something to tell in it.
_TELLS = re.compile(
    r"\b(?:tell|say|explain|add|ask|warn|state|claim|describe|know|remember|recall|think|"
    r"believe|suspect|doubt|want|need|offer|promise|agree|sell|mention|reveal|confirm|report|admit|"
    r"counsel|suggest|whisper|give|show|hope|fear|swear|recognize|advise|invite|pay|hire|seek|"
    r"share|pass|let)(?:s|es|ing)?\b|\b(?:heard|told|said)\b", re.I)


def _of_themselves(name: str, line: str) -> bool:
    """Is it how this person behaves, and nothing they would say?

    "She smiles at the guards and gives nothing away" stands on the page beside what
    she knows. What they did once is a story of theirs, and what they are is an answer.
    """
    if re.search(r"[\"\u201c\u201d]", line) or _TELLS.search(line):
        return False
    names = "|".join(re.escape(w) for w in name.split() if len(w) > 3 and w[0].isupper())
    does = re.match(
        r"(?:(?:When|Once|While|As|If|Though|However|In|Of)\b[^,]*, "
        r"|(?:Then|Sometimes|Often|Now) )?(?:[Tt]he )?"
        rf"(?:(?:{names or 'He'}|[Hh]e|[Ss]he)\b ?)+(?P<how>\W?(?:ll|s)\b)?,? ?"
        r"(?:\w+ly |also |then |now |just )*(?P<verb>[\w'\u2019]+) ?(?P<next>\w*)", line)
    if does is None:
        return False
    verb = does["verb"].replace("\u2019", "'").lower()
    if does["how"] or verb == "is":
        after = verb if does["how"] else does["next"]
        return not re.match(r"(?:an?|the|from|one|willing|ready|here)$|\w+ing$", after)
    return verb in ("will", "won't", "can", "can't", "doesn't", "isn't") or (
        verb.endswith("s") and verb not in ("was", "has", "possesses"))


def told(name: str, lines: list[str]) -> tuple[list[str], list[str]]:
    """Of a person's lines, what they may tell, and what has to be got out of them."""
    may, kept = [], []
    for line in lines:
        bare = _CREDIT.sub("", _FOR_THE_DM.sub("", _CODE.sub("", line))).strip()
        big = [c.isupper() for c in bare if c.isalpha()]
        if (not big or sum(big) > .7 * len(big) > 8 or re.match(r"[\u2014\u2013-]", bare)
                or rules(bare) or _ASIDE.search(bare) or _ADVICE.search(bare)):
            continue
        if _FORCED.search(bare):
            kept.append(bare)
        elif not _of_themselves(name, bare):
            may.append(bare)
    return may, kept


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
            may, kept = told(who["name"], who.get("knows", []))
            if gone := len(who.get("knows", ())) - len(may):
                say(f"{who['name'][:40]}: {gone} notes about them are not theirs to tell")
            who["knows"] = may
            who["hides"] = [*(who.get("hides") or ()), *kept]
            for key in ("knows", "hides"):
                who[key] = [x for x in who[key] if not (
                    rules(x) or _ASIDE.search(x) or _alike(x, shown))]
                if not who[key]:
                    del who[key]
        if "npcs" in scene:
            scene["npcs"] = [n for n in scene["npcs"]
                             if n.get("knows") or not _TO_FIGHT.search(n.get("wants") or "")]
        if "to_tell" in scene:
            scene["to_tell"] = [[n, x] for n, y in scene["to_tell"] for x in told(n, [y])[0]]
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
