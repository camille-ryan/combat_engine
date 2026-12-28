"""Who the party meets on a page, and how a scene opens. #2353.

The import read a page for who would *fight*. Somebody who only talks was in no scene,
so an adventure whose first page is a stranger with a job for the party opened with a
bare title and nobody to ask.

**The model points at sentences and copies nothing.** Every sentence of the page has a
number. Asked to copy, a 14B ran three sentences into one or tidied a scanned word, and
4 of 9 people it had found rightly were thrown away. A number cannot be misquoted.

The questions are asked apart, like `gist.py`'s, and most pages stop after the first:

* `MEET` -- whom do the heroes talk with here? It is given the plain page: with numbers
  it found people on pages of background.
* `FIRST` -- must a fight come before the talk? A page can hold the road, send the DM to
  a fight on the next page, and go on with the talk after it.
* `SEEN` -- what is read out on arriving, and the line that says how the party got here.
  It hands over a page of notes as gladly, so `_aloud` keeps what speaks to the players.
* `gist.NOW` -- is this page played at all? A roll of who lives in a town is not a
  meeting. Asked when nothing on the page is read out.
* `TELLS` -- who tells what, and what they would rather not say.
* `gist.INTENT` -- what each of them is after, and what they are seen doing.
* `ERRAND` -- on a page of hooks nobody is met. What is told is why the party came.
* `NEED` -- which few of those the party cannot go on without.

`fill` puts the answers into the scenes, and cuts what comes before play begins.
"""
from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from difflib import SequenceMatcher
from typing import TYPE_CHECKING, Any

from . import sight
from .gist import _AIMS, _FIGHTING, _SPEECHLESS, _WHEN, INTENT, NOW, _pages, _stems

if TYPE_CHECKING:
    from . import llm

#: **Verbatim literals**, all of them.
MEET = """\
You help run a fantasy adventure. The page is the secret notes of the person running it. List everybody the heroes TALK with when this page is played: somebody who greets them, hires them, asks them for help, warns them or tells them something.

Leave out anyone who is only talked about, anyone who only fights, and anyone the heroes would have to seek out somewhere else. If the page is background, advice, a summary of the adventure, or a list of different reasons the heroes might have to begin, the list is empty.

there  the heroes find them there, or they are the ones who receive the heroes
comes  the talk or the scene has begun, and then this one comes in, appears or joins

Reply with only JSON: {"people": [{"name": the page's own name for them, "words": a few words copied exactly from the page that show them talking with the heroes or joining them, "when": "there" or "comes"}]}"""  # noqa: E501

FIRST = """\
You help run a fantasy adventure. Every sentence of the page is numbered. The heroes talk with the people named below. Does the page say that something else has to happen first?

Look for words such as "after the heroes defeat ...", "once they escape ...", "when the fight is over" or "then begin the encounter on the next page".

fight    the heroes fight or flee from somebody before this talk
other    something else comes first: a journey, a search, a night
nothing  the page does not say, or the talk comes first

Reply with only JSON: {"line": the number of the sentence that says so, or 0, "first": "fight", "other" or "nothing", "who": whom they fight, or ""}"""  # noqa: E501

SEEN = """\
You help run a fantasy adventure. The page is the notes of the person running it, with every sentence numbered. Find two things.

aloud  the sentences to read out to the players as the heroes arrive. They often come after "Read:", and they speak to "you" and say what you see, hear or feel. Give all of them, in order. Leave out what somebody says, what happens later, and notes to the person running the game. Many pages have none.
way    the one sentence that says where the heroes are or what they are doing just before that: the road they are on, who sent for them, why they came. 0 if the page does not say

Reply with only JSON: {"aloud": [the numbers], "way": the number or 0}"""  # noqa: E501

TELLS = """\
You help run a fantasy adventure. Every sentence of the page is numbered. The heroes talk with the people named below. Pick out the sentences that hold what these people know and could tell the heroes, and say whose they are.

tells  the page has them say or explain it to the heroes, or gives it as something they would share
keeps  the page says they would rather not say it, lie about it, or say it only if pressed

Leave out what the heroes see for themselves, greetings, what the person running the game should do, rules, rewards and numbers. Give each sentence once, to the one person who would say it, in the order of the page.

Reply with only JSON: {"facts": [{"line": the number of the sentence, "who": the name, "how": "tells" or "keeps"}]}"""  # noqa: E501

NEED = """\
You help run a fantasy adventure. Below are things people will tell the heroes, numbered. Pick the ones the heroes cannot do without: what they are asked to do, where to go, and how to begin. Choose at most four. Leave out the rest, however interesting.

Reply with only JSON: {"need": [the numbers]}"""  # noqa: E501

ERRAND = """\
You help run a fantasy adventure. Every sentence of the page is numbered. The page offers different reasons the heroes might have for coming, often called hooks, and one of them is to be used. Take the FIRST reason on the page that is given in full. Pick the sentences the players must be told so they know why their heroes are here: who asked them or whom they look for, what for, and where. Choose two to six sentences, in order, all from that one reason.

Leave out rules, rewards, experience points, advice to the person running the game, and anything called an alternative.

Reply with only JSON: {"lines": [the numbers]}"""  # noqa: E501

MEND = """\
This text was scanned from a printed page and the scanner misread some letters: "8" for "g", "l1" for "h", words run together or split. Write the same text with the misread words put right. Change nothing else: keep every word, every name and the order.

Reply with only JSON: {"text": the text}"""  # noqa: E501

_N = {"type": "integer"}


def _obj(**fields: Any) -> dict[str, Any]:
    return {"type": "object", "required": list(fields), "properties": fields}


def _list(item: dict[str, Any], most: int) -> dict[str, Any]:
    return {"type": "array", "maxItems": most, "items": item}


def _str(most: int) -> dict[str, Any]:
    return {"type": "string", "maxLength": most}


_MEET = _obj(people=_list(_obj(
    name=_str(60), words=_str(200), when={"enum": ["there", "comes"]}), 5))
_FIRST = _obj(line=_N, first={"enum": ["fight", "other", "nothing"]}, who=_str(80))
_SEEN = _obj(aloud=_list(_N, 14), way=_N)
_NEED = _obj(need=_list(_N, 4))
_ERRAND = _obj(lines=_list(_N, 6))
_MEND = _obj(text=_str(2400))

#: The page offers several ways to begin and the DM picks: nobody meets all of them.
_CHOICES = re.compile(r"\b(?:adventure )?hooks?\b(?=\s*:|\s+below|\s+provides?)", re.I)
_HOOK = re.compile(r"\W*hook:", re.I)
_MORE_HOOKS = re.compile(r"^\W*(?:adventure hooks\b|hook:\s*\w)", re.I | re.M)
#: Not something a person would say, whatever the model thinks.
_NOT_SAID = re.compile(
    r"\b(?:XP|DC|DM|HP|AC)\b|\bvs\.|\b\d+ (?:successes|failures)\b"
    r"|\bchecks?\b|\bquest\b|\bplayers?\b|\bpage \d|\bup to you\b"
    r"|\balternative:|\bread:?$|[+\u2212]\d", re.I)
_ENTERS = re.compile(
    r"\b(?:comes?|walks?|steps?|strides?|climbs?|descends?|enters?|appears?|arrives?"
    r"|emerges?|joins?|jumps?)\b", re.I)
#: Shorter than this is a title, not a place anybody could picture.
SAYS_LITTLE = 60
#: Facts for one person. A page of history gives twenty, and nobody hears them all.
FACTS = 12


@dataclass
class Meeting:
    """One page's talk. Every line is the page's own, mended where it was misread."""

    #: `{"name", "comes", "wants", "looks"}`, in the page's order.
    people: list[dict[str, str]] = field(default_factory=list)
    #: Whom the party fights before this talk, or `""`; and the line that says so.
    after: str = ""
    after_line: str = ""
    #: Read out on arriving, and how the party comes to be there.
    aloud: str = ""
    way: str = ""
    #: On a page of hooks: why the party came, told to the players.
    errand: str = ""
    #: A story told to the reader, about other people.
    tale: bool = False
    tells: list[tuple[str, str]] = field(default_factory=list)
    keeps: list[tuple[str, str]] = field(default_factory=list)
    need: list[tuple[str, str]] = field(default_factory=list)


#: A line about the players' characters, or advice on what to say, is for the DM.
_FOR_THE_DM = re.compile(
    r"\b(?:characters?|PCs?|heroes|adventurers|party)\b|\bfor instance\b"
    r"|\byou (?:might|can|could|should|may) (?:say|have|use|let|also|want|decide|place)\b", re.I)
#: The people at the table. A page of talk that never names them is about others.
_US = re.compile(r"\b(?:characters?|PCs?|heroes|adventurers|party|players?|you|your)\b", re.I)
#: What the book says the party will do is no news of anybody's.
_THEY_DO = re.compile(
    r"(?:[^,.]{0,40}, )?(?:(?:If|After|Once|When|While|As) )?"
    r"the (?:characters|PCs|heroes|adventurers|party)\b", re.I)
#: A way in still holds the party, but not what might happen or a piece of a map.
_DM_ONLY = re.compile(r"\b(?:might|may|should|probably|map|you can)\b|\([A-Z]\)", re.I)
_READ_THIS = re.compile(
    r"^\W*(?:when [^.]{0,120})?read(?: aloud| the following)?[^.\n]{0,40}:", re.I | re.M)
#: A sentence and not a heading that stood beside it.
_WHOLE = re.compile(r"[.!?\u2026:][\"\u201d\u2019)]*$")
_SPEECH = re.compile(r"\u201c[^\u201d]*(?:\u201d|$)|\"[^\"]*(?:\"|$)")


def _aloud(lines: list[str], page: str) -> str:
    """The lines the model picked to read out, if they do speak to the players."""
    kept = [x for x in lines if _WHOLE.search(x)
            and not _NOT_SAID.search(x) and not _FOR_THE_DM.search(x)]
    if len(kept) * 2 < len(lines):
        return ""
    said = " ".join(kept)
    return said if _READ_THIS.search(page) or re.search(
        r"\b[Yy]ou(?:r|rself|rselves)?\b", _SPEECH.sub("", said)) else ""


def _is_heading(line: str, after: str) -> bool:
    words = re.findall(r"[^\W\d_][\w'\u2019\u00b7-]*", line)
    if not words or len(line) > 60 or line.rstrip()[-1] in ".,;!?\u201d\"-\u00ad":
        return False
    if sum(c.isupper() for c in line) > .7 * sum(c.isalpha() for c in line) > 3:
        return True
    big = [w for w in words if len(w) > 3]
    return bool(big) and all(w[0].isupper() for w in big) and after[:1].isupper() \
        and len(line) < 45


def sentences(page: str) -> list[str]:
    """The page as sentences, with headings and list points each on their own."""
    lines = [x.strip() for x in page.splitlines()]
    text = ""
    for n, line in enumerate(lines):
        line = re.sub(r"^>\s?|^#+\s+|\*+", "", line)
        if not line or re.fullmatch(r"\d{1,3}", line):
            text += "\x00"
        elif _is_heading(line, next((x for x in lines[n + 1:] if x), "")):
            text += f"\x00{line}\x00"
        elif point := re.match(r"(?:[+\u2726\u2022\u00b7\u271a-])\s+", line):
            text += f"\x00{line[point.end():]} "
        elif re.search(r"\w[-\u00ad\u00b7]$", line):
            text += line[:-1]
        else:
            text += line + " "
    out: list[str] = []
    for part in text.split("\x00"):
        flat = " ".join(re.sub(r"(\w)\s?[\u00ad]\s?(\w)", r"\1\2", part).split())
        out += [s for s in re.split(
            r"(?<=[.!?:][\"\u201d\u2019)]|.[.!?:])\s+(?=[\"\u201c\u2018(A-Z\d])", flat)
            if re.search(r"\w{2}", s)]
    return out


def as_mended(was: str, now: str) -> str:
    """The mended text, or the scan itself when more than its letters changed."""
    # A small model hands back the switch that keeps it from thinking aloud.
    now = " ".join(re.sub(r"/no_th\w*", "", now).split())
    close = SequenceMatcher(None, was.lower(), now.lower(), autojunk=False).ratio()
    said = len(was.split())
    return now if close >= .85 and abs(len(now.split()) - said) <= .15 * said + 1 else was


def reader(role: llm.Role, odd: Callable[[str], list[str]] = lambda _: [],
           ) -> Callable[..., Meeting | None]:
    """`(page text, has play begun) -> Meeting`, or `None` when no model answers.

    `odd` names the words of a text that look misread: only those are worth a question.
    """
    from . import llm
    from .ground import fold

    def ask(system: str, body: str, schema: dict[str, Any]) -> dict[str, Any]:
        got: dict[str, Any] = llm.structured(role, [
            {"role": "system", "content": system},
            {"role": "user", "content": body}], schema, tag="meet")
        return got

    def mend(text: str) -> str:
        if not odd(text):
            return text
        return as_mended(text, str(ask(MEND, text, _MEND).get("text", "")))

    def read(page: str, begun: bool = False) -> Meeting | None:
        out = Meeting()
        spoken = _SPEECH.findall(page)
        if len(spoken) > 2 and not _US.search(_SPEECH.sub("", page)):
            out.tale = True
            return out
        lines = sentences(page)
        body = "THE PAGE:\n" + "\n".join(f"{n}. {s}" for n, s in enumerate(lines, 1))

        def at(n: object) -> str:
            return lines[n - 1] if isinstance(n, int) and 0 < n <= len(lines) else ""

        try:
            seen = ask(SEEN, body, _SEEN)
            out.aloud = mend(_aloud([at(n) for n in seen.get("aloud", ())], page))
            way = re.sub(r"\s*\([^()]*\)", "", at(seen.get("way", 0)))
            way = re.sub(r"\bare assumed to be\b", "are", way)
            out.way = mend(way) if len(way.split()) > 5 and not (
                _NOT_SAID.search(re.sub(r"\bplayer characters", "characters", way))
                or _DM_ONLY.search(way) or way in out.aloud) else ""
            for x in ask(MEET, f"THE PAGE:\n{page}", _MEET).get("people", ()):
                name = " ".join(x["name"].split())
                # On the page under that name, and once.
                if not _stems(name) & _stems(fold(page)) or any(
                        _stems(name) & _stems(p["name"]) for p in out.people):
                    continue
                comes = x["when"] == "comes" or bool(_ENTERS.search(x["words"]))
                out.people.append({"name": name, "comes": _coming(x["words"])
                                   if comes and out.people else ""})
            if not begun and (
                    len(_CHOICES.findall(page)) > 1 or _MORE_HOOKS.search(page)):
                # Nobody on it stands before the party: it is why they set out.
                out.people.clear()
                # From the first of them on: what stands before is the villain's plan.
                top = next((n for n, x in enumerate(lines) if _HOOK.match(x)), 0)
                ways = "THE PAGE:\n" + "\n".join(
                    f"{n}. {x}" for n, x in enumerate(lines, 1) if n > top)
                picked = [at(n) for n in ask(ERRAND, ways, _ERRAND).get("lines", ()) if n > top]
                out.errand = mend(" ".join(dict.fromkeys(
                    x for x in picked if _WHOLE.search(x) and x[-1] != ":"
                    and not _NOT_SAID.search(x.replace("player character", "")))))
                return out
            if out.people and not out.aloud and ask(
                    NOW, f"THE PAGE:\n{page}", _WHEN).get("page") == "about":
                out.people.clear()
            if not out.people:
                return out
            who = "\n\nTHE PEOPLE: " + ", ".join(p["name"] for p in out.people)
            first = ask(FIRST, body + who, _FIRST)
            if first.get("first") == "fight" and (said := at(first.get("line", 0))):
                out.after, out.after_line = str(first.get("who", "")) or said, said
            for p in list(out.people):
                aim = ask(INTENT, f"THE PAGE:\n{page}\n\nTHE BEING: {p['name']}", _AIMS)
                p["wants"] = mend(aim["wants"].strip().rstrip("."))
                doing = aim["doing"].strip().rstrip(".")
                p["looks"] = "" if p["comes"] or _FIGHTING.search(doing) else mend(doing)
            facts = ask(TELLS, body + who, _tells([p["name"] for p in out.people]))
            told: list[tuple[int, str]] = []
            for x in facts.get("facts", ()):
                said, name = at(x["line"]), x["who"]
                if (not said or _NOT_SAID.search(said) or said[-1] == ":" or _THEY_DO.match(said)
                        or len(said.split()) < 4 or said in out.aloud):
                    continue
                if x["how"] == "keeps":
                    out.keeps.append((name, mend(said)))
                elif x["line"] not in [n for n, _ in told]:
                    told.append((x["line"], name))
            if told:
                asked = "\n".join(f"{n}. {at(n)}" for n, _ in told)
                need = ask(NEED, asked, _NEED).get("need", ())
                kept = [t for t in told if t[0] in need]
                rest = [t for t in told if t[0] not in need][:FACTS - len(kept)]
                for n, name in sorted(kept + rest):
                    out.tells.append((name, line := mend(at(n))))
                    if n in need:
                        out.need.append((name, line))
            # Nothing to say and nothing they want: a name on the page, and no talk.
            out.people = [p for p in out.people if p["wants"] or any(
                p["name"] == name for name, _ in out.tells + out.keeps)]
        except llm.NoModel:
            return None
        return out

    return read


def _tells(names: list[str]) -> dict[str, Any]:
    return _obj(facts=_list(_obj(
        line=_N, who={"enum": names}, how={"enum": ["tells", "keeps"]}), 24))


def _coming(words: str) -> str:
    """How they come in, as `Npc.comes` wants it: from the verb on."""
    hit = _ENTERS.search(words)
    if not hit:
        return "comes in"
    said = re.sub(r"\b(?:the )?(?:heroes|characters|PCs|party|adventurers|them)\b", "you",
                  re.split(r"[.;]", words[hit.start():])[0])
    return " ".join(said.split()).strip(" ,") or "comes in"


def _npc(who: dict[str, str], met: Meeting) -> dict[str, Any]:
    out: dict[str, Any] = {"name": who["name"]}
    for key, facts in (("knows", met.tells), ("hides", met.keeps)):
        if said := [sight.as_note(sight.to_you(x), who["name"])
                    for name, x in facts if name == who["name"]]:
            out[key] = said
    return out | {k: who[k] for k in ("comes", "wants", "looks") if who.get(k)}


def _seat(scene: dict[str, Any], met: Meeting) -> None:
    """Put the people of this page into a scene, beside any it already has."""
    have = scene.setdefault("npcs", [])
    for who in met.people:
        new = _npc(who, met)
        same = next((n for n in have if _stems(n["name"]) & _stems(new["name"])), None)
        if same is None:
            have.append(new)
        else:
            same |= {k: v for k, v in new.items() if k in ("knows", "hides")}
    if met.need:
        scene["to_tell"] = [[name, sight.to_you(x)] for name, x in met.need]


def _shown(met: Meeting) -> str:
    # "2 wolves (W) As the characters ...": the list of foes beside it is no part of it.
    way = re.sub(r"^(?:\d+ [a-z][a-z' ()-]*(?:\([A-Z]\) ?)?)+(?=[A-Z][a-z]* )", "", met.way)
    way = re.sub(
        r"^(?:At the (?:beginning|start) of the adventure|As the adventure (?:begins|starts)"
        r"|When the adventure (?:begins|starts)),? ", "", way)
    way = sight.to_you(re.sub(r" (?=[.,;!?])", "", way)) if way else ""
    return "\n\n".join(x for x in (
        way if met.aloud or met.errand else "", sight.to_you(met.errand), met.aloud) if x)


#: What a page prints when somebody on it is there to be fought.
_FOUGHT = re.compile(
    r"\b(?:initiative|encounter level|hit points|HP|hp|AC|THAC0|#AT|stat(?:istic)?s? block)\b")


#: How a book says that play starts on this page.
_BEGINS = re.compile(
    r"\b(?:the|this) (?:adventure|story) (?:properly )?(?:begins|starts|opens)\b"
    r"|\b(?:begin|start|open)s? (?:the|this) (?:adventure|story)\b"
    r"|\bat the (?:beginning|start) of [^.]{3,40}, the (?:player )?"
    r"(?:characters|pcs|heroes|party)\b", re.IGNORECASE)


def _comes_after(met: Meeting, page: str) -> bool:
    """Is what's read out further down the page than what these people tell?

    Not when it brings in one of them: then it is how the party comes to them.
    """
    if any(_stems(p["name"]) & _stems(met.aloud) for p in met.people):
        return False
    flat = " ".join(sentences(page))

    def at(text: str) -> int:
        return flat.find(" ".join(text.split()[:5]))

    news = [n for _, x in met.tells if (n := at(x)) >= 0]
    return bool(met.aloud and news) and at(met.aloud) > min(news)


def fill(raw: dict[str, Any], page_text: Callable[[int], str],
         read: Callable[[int, str, bool], Meeting | None],
         say: Callable[[str], None] = print) -> dict[str, Any]:
    """The same adventure with the people it talks with put in, and a real first scene.

    **A talk the page puts after a fight goes after that fight.** The scene keeps what is
    seen on arriving, and the people wait in a scene of their own past the fight. **A
    fight that breaks into a talk comes after it**, and the talk keeps what is known.

    **Play starts at the first scene where something happens**: words to read out,
    somebody to meet, or somebody who attacks. What comes before is the book talking to
    the DM. It is listed in `_before`, not dropped in silence.
    """
    scenes: list[dict[str, Any]] = [dict(s) for s in raw["scenes"]]
    chain = {s["id"]: s for s in scenes}
    starts = {_pages(s)[0] for s in scenes if s["kind"] != "rest"}

    def after(here: dict[str, Any], new: dict[str, Any]) -> None:
        """Put `new` on every way on from `here`, choices and their fights included."""
        on = list(here.get("exits", ()))
        new["exits"] = on
        for s in (here, chain.get(f"{here['id']}-if", {})):
            if s.get("exits") == on:
                s["exits"] = [new["id"]]
            for a in s.get("affordances", ()):
                if on and a.get("leads_to") == on[0]:
                    a["leads_to"] = new["id"]
        scenes.insert(scenes.index(here) + 1, new)
        chain[new["id"]] = new

    def before(here: dict[str, Any], new: dict[str, Any]) -> None:
        """Put `new` on every way into `here`, and `here` behind it."""
        for s in scenes:
            s["exits"] = [new["id"] if x == here["id"] else x for x in s.get("exits", ())]
            for a in s.get("affordances", ()):
                if a.get("leads_to") == here["id"]:
                    a["leads_to"] = new["id"]
        new["exits"] = [here["id"]]
        scenes.insert(scenes.index(here), new)
        chain[new["id"]] = new

    def talk(page: int, met: Meeting, base: dict[str, Any], tail: str) -> dict[str, Any]:
        lead = met.people[0]["name"]
        new = {"id": f"{base['id']}-{tail}", "kind": "roleplay",
               "name": f"Meeting {lead}", "_pages": f"{page}-{page}",
               "brief": " ".join(page_text(page).split())[:1200],
               "sets": f"{lead} is here."}
        if base.get("level"):
            new["level"] = base["level"]
        _seat(new, met)
        return new

    def the_fight(here: dict[str, Any], page: int, met: Meeting) -> dict[str, Any] | None:
        """The fight this talk waits for: the one it names, or else the next one."""
        near = []
        for s in scenes[scenes.index(here):]:
            if s["kind"] == "rest" or _pages(s)[0] > page + 2 or s["id"].endswith("-if"):
                continue
            foes = s.get("foes") or chain.get(f"{s['id']}-if", {}).get("foes") or ()
            if foes:
                near.append((s, set().union(*(_stems(f["name"]) for f in foes))))
        named = _stems(f"{met.after} {met.after_line}")
        return next((s for s, them in near if them & named), near[0][0] if near else None)

    alive: set[str] = set()
    spare: set[str] = set()
    #: Who waits past a fight, by the id of that fight: the page before said so.
    past: dict[str, list[set[str]]] = {}
    errand = ""
    #: By page, who has been seated from it: two scenes may share one.
    seated: dict[int, set[str]] = {}
    #: The page play begins on, or 0.
    opening = 0
    #: The page of the errand they are on, or 0.
    hooked = 0
    for scene in list(scenes):
        if scene["kind"] == "rest" or scene["id"].endswith("-if"):
            continue
        # Somebody met or fought: a hook printed from here on is a side job, and
        # whoever offers it stands before the party.
        earlier = scenes[:scenes.index(scene)]
        begun = any(s.get("npcs") or s.get("foes") for s in earlier)
        fought = any(s["kind"] == "combat" and not s["id"].endswith("-if") for s in earlier)
        for page in _pages(scene):
            if page != _pages(scene)[0] and page in starts:
                continue
            body = page_text(page)
            met = read(page, body, begun) if body.strip() else None
            if met is None:
                continue
            opens = page == _pages(scene)[0]
            if not fought and (met.aloud or met.errand or met.way) and (
                    _BEGINS.search(" ".join(body.split()))):
                # A hook goes first: why the party came is told before they arrive.
                opening = hooked or page
            if (met.tale and opens and scene["kind"] == "roleplay"
                    and f"{scene['id']}-if" not in chain):
                spare.add(scene["id"])
                say(f"p{page}: a story about other people")
                break
            shown = _shown(met)
            if opens and met.errand and errand:
                spare.add(scene["id"])
                say(f"p{page}: more ways to begin, and one is enough")
                break
            errand = errand or met.errand
            hooked = hooked or (page if met.errand else 0)
            if opens and met.errand:
                # What was read off this page before was the book talking to the DM.
                scene["sets"] = shown
            seen = str(scene.get("sets", ""))
            if opens and shown and (
                    len(seen) < max(SAYS_LITTLE, len(scene.get("name", "")) + 5)
                    # The same words, and more of them.
                    or (met.aloud[:40] and seen.startswith(met.aloud[:40])
                        and len(shown) > len(seen))):
                scene["sets"] = shown
            if opens and (met.aloud or met.errand):
                alive.add(scene["id"])
            if not met.people:
                continue
            dumb = [_stems(f["name"]) for s in (scene, chain.get(f"{scene['id']}-if", {}))
                    for f in s.get("foes", ()) if _SPEECHLESS & set(f.get("words", ()))]
            met = replace(met, people=[p for p in met.people if not any(
                _stems(p["name"]) & d for d in dumb)])
            if not met.people:
                continue
            again = seated.setdefault(page, set())
            met = replace(met, people=[p for p in met.people if p["name"] not in again])
            if not met.people:
                continue
            again |= {p["name"] for p in met.people}
            names = ", ".join(p["name"] for p in met.people)
            fights = scene["kind"] == "combat"
            if met.after:
                where = scene if fights else the_fight(scene, page, met)
                if where is not None:
                    after(where, talk(page, met, scene, f"after-p{page}"))
                    past.setdefault(where["id"], []).extend(_stems(p["name"]) for p in met.people)
                    say(f"p{page}: {names}, once the fight in {where['name']!r} is over")
                    continue
            if fights:
                # A fight in stages: somebody to talk with, and then the attack. Those
                # with nothing to tell only shout, and stay in the fight.
                tell = {name for name, _ in met.tells}
                met = replace(met, people=[
                    p for p in met.people if p["name"] in tell
                    and not any(_stems(p["name"]) & s for s in past.get(scene["id"], ()))])
                if opens and met.people and not (
                        re.match(r"encounter\b", scene["name"], re.I) or _FOUGHT.search(
                            " ".join(page_text(n) for n in _pages(scene)))):
                    # Somebody talked about, and no enemy of this page's.
                    scene["kind"] = "roleplay"
                    for key in ("foes", "xp", "level"):
                        scene.pop(key, None)
                    _seat(scene, met)
                    if met.aloud:
                        scene["sets"] = shown
                    alive.add(scene["id"])
                    say(f"p{page}: {names}, and nobody there to fight")
                elif opens and met.people:
                    before(scene, talk(page, met, scene, f"first-p{page}"))
                    alive.add(f"{scene['id']}-first-p{page}")
                    say(f"p{page}: {names}, before the fight in {scene['name']!r}")
                continue
            if opens and _comes_after(met, body):
                before(scene, talk(page, met, scene, f"first-p{page}"))
                alive.add(f"{scene['id']}-first-p{page}")
            elif opens:
                _seat(scene, met)
                alive.add(scene["id"])
            else:
                after(scene, talk(page, met, scene, f"meets-p{page}"))
            say(f"p{page}: {names}")
    for scene in scenes:
        # A bare title with nobody there: the book is talking to the DM.
        if scene["kind"] == "roleplay" and scene["id"] not in alive and not (
                scene.get("npcs") or scene.get("affordances") or f"{scene['id']}-if" in chain
        ) and len(scene.get("sets", "")) < max(SAYS_LITTLE, len(scene["name"]) + 5) and all(
                page_text(n).strip() for n in _pages(scene)):
            spare.add(scene["id"])
    if len(spare) == len(scenes):
        spare.clear()
    # Whoever a rest was for may be out of the book by now, or before its beginning.
    begun, tired = not opening, False
    for s in scenes:
        begun = begun or _pages(s)[0] == opening
        if s["kind"] == "rest" and begun:
            if not tired:
                spare.add(s["id"])
            tired = False
        elif begun and s["id"] not in spare:
            tired = tired or bool(s.get("foes")) or f"{s['id']}-if" in chain
    for sid in spare:
        on = chain[sid]["exits"]
        for s in scenes:
            s["exits"] = [y for x in s.get("exits", ()) for y in (on if x == sid else (x,))]
            for a in s.get("affordances", ()):
                if a.get("leads_to") == sid:
                    a["leads_to"] = on[0] if on else ""
    order = [s["id"] for s in scenes if s["id"] not in spare and not s["id"].endswith("-if")]
    first = next((n for n, i in enumerate(order)
                  if i in alive or chain[i]["kind"] == "combat"), 0)
    # Where the book says it begins, over a summary or a list of who is who.
    # A page that only says so, with its words to read out on the next, is not it.
    first = max(first, next((n for n, i in enumerate(order) if chain[i]["kind"] != "rest"
                             and _pages(chain[i])[0] == opening), 0))
    left = [*order[:first], *sorted(spare)]
    gone = {x for i in left for x in (i, f"{i}-if")}
    if first:
        say(f"play begins at {chain[order[first]]['name']!r}; before it, for the DM: "
            + ", ".join(repr(chain[i]["name"]) for i in order[:first]))
    return {**raw, "start": order[first],
            "scenes": [s for s in scenes if s["id"] not in gone],
            "_before": [{k: chain[i].get(k) for k in ("id", "name", "_pages", "brief")}
                        for i in left]}
