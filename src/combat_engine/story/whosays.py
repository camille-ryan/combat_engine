"""Who answers, what they do and what they say: the DM's reply, a line a person. #2354.

The DM used to write one free paragraph about everybody at once. It gave lines to the
wrong people, had one man come down the stairs three times and let him deny what the
page says he wants. Now it fills in a form: who (only somebody who is here), what they
do, what they say. The code puts the sentence together, and reads each line first.

Nothing in here asks a model.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from typing import Any

from . import kinds
from .heard import read_line

#: **A verbatim literal**, measured on 30 talks with a 7B.
SYSTEM = """\
You play the people the party is talking to. Fill in one line for each person
under WHO ANSWERS.

"does": what their hands or face do while they speak, in three to eight words.
The first word is a verb that ends in "s". It fits this person, this place and
what was just said, and it is new each time. Nobody arrives, leaves or goes
anywhere. Leave it empty if there is nothing to show.

"says": the words out of their mouth, in their own voice, as "I". One or two
short sentences that answer what the party has just said or done, and nothing
more. No quotation marks and nobody else's words.

They know what is under THE SCENE and what is under their own name, and never
say that they do not. Nothing they say goes against it. They make up no names,
places or numbers.

They do not speak or act for anybody in the party."""


#: A verbatim literal too. Where nobody in the place answers: a challenge, an empty
#: room. #2364.
PLACE = """\
You tell a player what comes of what their hero has just done. Write two short
sentences in "happens".

The first sentence shows the deed under WHAT WAS TRIED while it is done, and
whether it works or fails, as told there. Say it to the player, as "you", and in
other words than theirs. The second sentence is one small thing they see, hear
or feel at that spot while they do it.

The party is at the place under WHERE THEY ARE, or where the deed has taken
them from there. Everything you write about is there already: nobody finds a
thing, a door or a way that you have not been told of. Nothing else changes:
nothing opens, breaks, wakes, glows or goes away, and nobody there changes their
mind, unless you have been told so. Do not name anybody in the party, and do not
write what they say, think or feel. Do not say that they are through, or that it
is over. Do not talk about success, luck or the task. Make up no names and no
new places."""

HAPPENS = {
    "type": "object", "properties": {"happens": {"type": "string"}},
    "required": ["happens"], "additionalProperties": False,
}

#: Parts of a place, one line for each kind. A reply may only have a kind that the
#: scene, its ways through or the talk so far has.
_PARTS = tuple(frozenset(line.split()) for line in """
room chamber hall hallway parlour bedroom
corridor passage passageway hallway tunnel
stair stairs staircase stairway stairwell steps
door doors doorway doorways gate gates
ceiling rafters beams
cellar basement
cave cavern caverns caves grotto
crypt tomb catacomb catacombs
forest woods wood trees tree undergrowth
river stream creek brook
road street streets alley alleys lane path trail
field fields meadow farmland farm
hill hills slope ridge cliff valley mountain mountains
market square plaza
fireplace hearth
ship deck dock harbour
bridge
window windows
tower battlements
rain storm
snow
""".strip().splitlines())


#: Said of other things too: "steps forward", "a path to peace", "carved of wood".
_OFTEN = frozenset(("steps", "path", "wood", "tower", "deck"))


def elsewhere(text: str, place: str) -> str:
    """The first part of a place in `text` that `place` has not got, or `""`."""
    have, seen = set(_words(place)), _words(text)
    return next((w for w in seen if w not in _OFTEN and (kinds := [p for p in _PARTS if w in p])
                 and not any(p & have for p in kinds)), "")


def new_only(text: str, before: Iterable[str]) -> str:
    """`text` without the sentences that say again what `before` has said."""
    return " ".join(x for x in re.findall(r"[^.!?]+[.!?]*", text)
                    if not any(_runs(b, x, 7) for b in before)).replace("  ", " ").strip()


#: What a small model makes happen so that a deed has done something. Fine where the page
#: or a roll says so, and else nobody won it. #2377.
_CLAIMS = re.compile(
    r"\b(?:hidden|secret|faint|worn|narrow) (?:\w+ )?(?:passage|lever|door|path|trail|way)\b"
    r"|\bunlock\w*|\breveal\w*|\bglow\w*|\bpuls(?:es?|ing)\b"
    r"|\bg(?:ives?|iving|ave) way\b|\bcollaps\w*|\bcrumbl\w*|\bvanish\w*|\bdisappear\w*"
    r"|\bfad(?:es?|ing|ed)\b|\blower(?:s|ed|ing)? (?:its|his|her|their) \w+", re.I)
_NO = re.compile(r"\b(?:no|not|nothing|nobody|never|without)\b|n't\b", re.I)
#: The dice, told as a story.
_OF_DICE = re.compile(r"\b(?:success|successful|narrowness|the task)\b", re.I)


def unearned(happens: str, place: str) -> str:
    """What a reply has happen that nothing says did, or `""`."""
    told = _roots(place)
    for one in _sentences(happens):
        for hit in _CLAIMS.finditer(one):
            if not _NO.search(one[:hit.start()]) and _roots(hit[0]) - told:
                return hit[0].lower()
    return ""


def amiss(happens: str, *, place: str, party: Iterable[str], kinds: Iterable[str],
          notes: str, typed: Iterable[str]) -> str:
    """What is wrong with a reply about the place, or `""`."""
    if not happens.strip():
        return "it said nothing new"
    if other := elsewhere(happens, place):
        return f"there is no {other} where they are"
    for name in party:
        if re.search(rf"\b{re.escape(name.split()[0])}\b", happens):
            return f"it wrote about {name}, who is in the party"
    for what in kinds:
        if re.search(rf"\bthe {re.escape(what.split()[-1])}\b", happens, re.I):
            return f"it wrote about the {what.split()[-1]}, who is in the party"
    if re.search(r'["\u201c]', happens):
        return "somebody spoke in it"
    if _runs(notes, happens, 5):
        return "it read out its instructions"
    if claim := unearned(happens, place):
        return f"nobody told you of this: {claim}"
    if dice := _OF_DICE.search(happens):
        return f"it spoke of {dice[0].lower()}, and the player wants to see the place"
    # A deed is shown in some of the same words. Those and nothing else is an echo.
    if any(_runs(x, happens, 5) for x in typed) and len(
            _roots(happens) - _roots(" ".join(typed))) < 4:
        return "it said the player's own words back"
    return ""


def sound(happens: str, **known: Any) -> str:
    """The sentences of a refused reply that have nothing wrong with them. #2377."""
    return " ".join(x.strip() for x in re.findall(r"[^.!?]+[.!?]+", happens)
                    if len(_words(x)) > 3 and not amiss(x, **known))


def _sentences(text: str) -> list[str]:
    return [x.strip() for x in re.findall(r"[^.!?]+[.!?]+", text)]


def not_by(happens: str, name: str) -> str:
    """Why this doesn't show `name` doing it, or `""`. The player had asked them. #2373."""
    first = next(iter(_sentences(happens)), "")
    if re.search(rf"\b{re.escape(name)}\b", first, re.I) and not re.match(r"you\b", first, re.I):
        return ""
    return f"{name} does this and not the player, and the first sentence has to say so"


def given_to(happens: str, name: str) -> str:
    """The reply without what it has the player do, and with the one who was asked."""
    rest = [x for x in _sentences(happens) if not re.match(r"you\b", x, re.I)]
    return " ".join((f"{name} does as you ask.", *rest))


def schema(names: Sequence[str]) -> dict[str, Any]:
    """The form. Only somebody who is answering can be named in it."""
    return {
        "type": "object",
        "properties": {"lines": {
            "type": "array", "minItems": 1, "maxItems": len(names),
            "items": {
                "type": "object",
                "properties": {
                    "who": {"type": "string", "enum": list(names)},
                    "does": {"type": "string"},
                    "says": {"type": "string"},
                },
                "required": ["who", "does", "says"],
                "additionalProperties": False,
            }}},
        "required": ["lines"], "additionalProperties": False,
    }


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z']+", text.lower().replace("\u2019", "'"))


#: Small words, and the ones a talk is full of whoever is talking.
_SMALL = frozenset(re.findall(r"\w+", """
    the a an of to in on at by for and or but with from that this these those there here it
    its is are was were be been has have had do does did not no nor so as if than then he
    she they them his her their him i me my we us our you your who what which where when why
    how any all some one two such speak spoken about know knew known heard hear never
    nothing anything something thing things tell told say said"""))


def _roots(text: str) -> set[str]:
    return {w.removesuffix("'s").rstrip("s") for w in _words(text)
            if w not in _SMALL and len(w) > 2}


_DENIES = re.compile(
    r"\b(?:(?:have|has|'ve|had) (?:never|not) (?:heard|seen|known)(?: of| about)?|"
    r"never (?:heard|knew)(?: of| about)?|"
    r"(?:know|knew|heard) (?:nothing|little|naught)(?: of| about)?|"
    r"(?:do not|don't|did not|didn't) know(?: of| about| anything about)|"
    r"(?:am|'m) not (?:aware|familiar)(?: of| with)?|"
    r"(?:have|'ve) no (?:idea|knowledge)(?: of| about| what)|"
    r"what (?:is|are)(?= (?:this|that|these|those)\b))\b([^.!?;]*)", re.I)
#: Coming into a place or going out of it, about the one who does it.
_MOVES = re.compile(
    r"\b(?:arrives?|enters?|appears?|emerges?|descends?|departs?|leaves(?! (?:a|the|his|her|"
    r"their|it) )|(?:comes?|steps?|walks?|strides?|hurries|runs?|climbs?|goes|heads?|rushes|"
    r"moves?|leads? (?:them|you|the party|everyone))\s+(?:\w+ly\s+)?"
    r"(?:in|into|inside|out|outside|down|up|off|away|through|towards? the (?:door|stairs|"
    r"tower|gate|road))\b)", re.I)
#: "Name nods", "Name is", said of somebody other than the one whose line it is.
_VERB = r"\s+(?:\w+ly\s+)?(?!as\b|his\b|this\b|is\b\s*$)[a-z]+s\b"


def _calls(text: str, name: str) -> list[str]:
    """What stands behind a name as what that person is: "Asmiel, the elf avenger"."""
    return re.findall(rf"\b{re.escape(name)},?\s+(?:the|an?|our)\s+([^,.!?;\"]+)", text)


#: Somebody giving their own name, which is no talk of somebody else.
_GIVES_NAME = (r"(?:\bam|'m|\u2019m|\bnames?(?:'s|\u2019s| is)|\bme|\bas|"
               r"\b(?:this|here|it) is)\s+")
_SOMEBODY = re.compile(r"\b(?:he|she|him|her|his|hers)\b", re.I)


def as_another(who: str, says: str, asked: str = "") -> bool:
    """Does `who` speak of themselves as of somebody else? #2433.

    "Keeping an eye on Tam is no work for me," said Tam. With `asked`, the line it answers,
    also "No, he's not with me", from the one who was asked about.
    """
    first = re.escape(who.split()[0])
    # A place can be named after a person, or the other way about.
    own = rf"(?:{re.escape(who)}|{first})\b(?!(?:'s|\u2019s)?\s+[A-Z])"
    if first[0].isupper() and first not in ("The", "A", "An", "Old", "One") and re.search(
            rf"\b{own}", re.sub(_GIVES_NAME + own, " ", says)):
        return True
    return bool(named_in(asked, [who]) and re.match(
        r"\s*(?:(?:no|yes|aye|oh|well)\b\W*)?(?:he|she)\b", says, re.I))


def asks_after(who: str, asked: str) -> bool:
    """Is it who or where `who` is, asked of them as of somebody else? #2641."""
    them = rf"(?:he|she|they|him|her|them|{re.escape(who)}|{re.escape(who.split()[0])})"
    return bool(re.search(
        rf"\b(?:where|who)(?:'s|\u2019s)?\b[^.?!]*\b{them}\b(?!'s|\u2019s| \w+(?:'s|\u2019s))"
        rf"|\b(?:is|are) {them} (?:here|there|with|around|about|coming|alive|well)\b"
        rf"|\b(?:know|seen|met|what about|what of|asking (?:for|about)|looking for) {them}\b",
        asked, re.I)) and not re.search(
        r"\byours?\b|\b(?:do|did|are|were|have|can|will|would) you\b(?! (?:know|seen|met))",
        asked, re.I)


def touches(one: str, two: str) -> bool:
    """Do they speak of the same thing: one word that matters in both?"""
    return bool({w[:6] for w in _roots(one)} & {w[:6] for w in _roots(two)})


def denies(says: str) -> bool:
    """"I have never heard of it.\""""
    return bool(_DENIES.search(says) or re.search(
        r"\b(?:do not|don't|don\u2019t|couldn't|could not|cannot|can't) (?:know|say|tell)\b",
        says, re.I))


def not_here(says: str, here: Iterable[str], asked: str = "") -> str:
    """Whoever is in the room and this line says is not, or `""`. #2433.

    "No, Tam is not with me," with Tam at the table. Or "No, he isn't," to a question
    (`asked`) that names him.
    """
    gone = (r"(?:is|'s|\u2019s|are|'re|\u2019re)?\s*(?:not|isn't|isn\u2019t|aren't|aren\u2019t)"
            r"\s+(?:in\s+)?(?:here|with\s+(?:me|us|you))\b")
    for name in here:
        first = re.escape(name.split()[0])
        he = r"|he|she|they" if named_in(asked, [name]) else ""
        if re.search(rf"\b(?:{re.escape(name)}|{first}{he})\s*{gone}", says, re.I):
            return name
    return ""


def by_name(who: str, says: str, sorts: Iterable[str]) -> str:
    """The line with their name where they gave what they are for one. #2433.

    "I am Longtooth Shifter, a cleric" is no way to say who you are.
    """
    what = "|".join(re.escape(x.title()) for x in sorts)
    return re.sub(rf"\b(I am|I'm|I\u2019m|[Mm]y name is) (?:[A-Z][\w-]+ )?(?:{what})\b",
                  lambda m: f"{m[1]} {who.split()[0]}", says) if what else says


def one_of_us(who: str, note: str) -> str:
    """A note that has the speaker in a list, with "I" in that place."""
    name = rf"(?:{re.escape(who)}|{re.escape(who.split()[0])})"
    return re.sub(rf"(?:(?<=, )|(?<=\band )|^){name}(?=,? and\b|,? (?:were|have|had|are)\b)",
                  "I", note)


def talked_about(text: str, name: str) -> bool:
    """Is this person spoken of, to somebody else? "And Tam, is he with you?"."""
    first = re.escape(name.split()[0])
    return bool(named_in(text, [name]) and (_SOMEBODY.search(text) or re.search(
        rf"\b(?:about|where is|where's|who is|who's|know|seen|met|trust)\s+(?:\w+ )?{first}\b",
        text, re.I)))


def wrong(who: str, does: str, says: str, *, knows: str, here: Iterable[str],
          party: dict[str, str], sorts: Iterable[str], voice: str = "",
          before: Iterable[str] = (), typed: Sequence[str] = ()) -> str:
    """What is wrong with one person's line, for the writer to read, or `""`.

    `knows` is the scene and all this person may say. `party` is every hero's name and
    what they are, `sorts` every class and ancestry there is, `before` what has been
    said in this scene and `typed` what the player wrote.
    """
    line = f"{does}. {says}"
    if not says.strip() and not does.strip():
        return "it was empty"
    known = _roots(knows)
    for said in _DENIES.findall(says):
        if _roots(said) & known or re.match(
                r"\s*(?:it|this|that|them|such|you mean)\b", said, re.I):
            return f"{who} knows about that, and said that they do not"
    if _MOVES.search(does):
        return f"{who} is already here and stays here"
    here = list(here)
    others = [n for n in (*here, *party) if n != who]
    first = [re.escape(n.split()[0]) for n in others if n]
    if first and re.search(rf"\b(?:{'|'.join(first)}){_VERB}", does):
        return "it said what somebody else does"
    if re.match(rf"\s*(?:{re.escape(who.split()[0])}|he|she){_VERB}", says):
        return f"{who} spoke of themselves as somebody else"
    if as_another(who, says, " ".join(typed)):
        return f"{who} is the one who speaks, and says \"I\""
    if gone := not_here(says, here, " ".join(typed)):
        return f"{gone} is here"
    kinds = {s.lower() for s in sorts if s}
    for name, what in party.items():
        for called in _calls(line, name.split()[0]):
            if any(w in kinds and w not in _words(what) for w in _words(called)):
                return f"{name} is {what}"
    met = {w for what in party.values() for w in _words(what)} | set(_words(knows))
    if stray := [w for w in _words(line) if w in kinds and w not in met]:
        return f"there is no {stray[0]} here"
    if reads_out(says, voice):
        return "it read out how they speak"
    if any(_runs(x, says, 6) for x in before):
        return "they have said that already"
    if any(_runs(x, line, 5) for x in typed):
        return "it said the player's own words back"
    return ""


def _runs(one: str, two: str, n: int) -> bool:
    """`n` words running of the one in the other."""
    a, b = _words(one), f" {' '.join(_words(two))} "
    return any(f" {' '.join(a[i:i + n])} " in b for i in range(len(a) - n + 1))


_WHOSE = {**dict.fromkeys(("his", "her", "their", "my", "its", "your"), "my"),
          **dict.fromkeys(("himself", "herself", "themselves", "themself", "itself"), "myself")}


def reads_out(says: str, voice: str) -> bool:
    """Four words running of how somebody speaks, said aloud. #2720.

    "Trips over his own feet" came back as "trips over my own feet".
    """
    mine, said = (" ".join(_WHOSE.get(w, w) for w in re.findall(r"[a-z0-9']+", x.lower()))
                  for x in (voice, says))
    return _runs(mine, said, 4)


#: What can stand by itself after a name. "Name stirs." cannot.
_ALONE = frozenset(("nods", "shrugs", "smiles", "frowns", "sighs", "bows", "laughs", "winks"))


_WHERE = "away|back|around|down|up|forward|again|closer|aside|over|him|her|them|once|twice"


def clean(who: str, does: str, says: str) -> tuple[str, str]:
    """The two halves without quote marks, the speaker's own name or a full stop."""
    says = " ".join(re.sub(r'["\u201c\u201d*]', " ", says).split())
    says = re.sub(rf"^(?:{re.escape(who)}|{re.escape(who.split()[0])})"
                  r"(?:\s+says)?\s*[:,]\s*", "", says)
    does = " ".join(re.sub(r'["\u201c\u201d*]', " ", does).split()).strip(" .")
    does = re.sub(rf"^(?:{re.escape(who)}|{re.escape(who.split()[0])}|he|she|they|I)\s+",
                  "", does, flags=re.I)
    if says and says[-1] not in ".!?":
        says += "."
    # A verb in the form it has beside a name, or it is not used at all.
    if does and not re.match(
            r"(?:\w+ly )?(?!his\b|this\b|as\b)[a-z]+s\b", does[:1].lower() + does[1:]):
        does = ""
    words = does.lower().split()
    if len(words) == 1 and words[0] not in _ALONE:
        does = ""
    if len(words) == 2 and not re.search(rf"ly$|^(?:{_WHERE})$", words[1]):
        does = ""       # "strokes beard"
    return does[:1].lower() + does[1:], says


def aloud(speech: str) -> str:
    """A companion's words without what they do meanwhile: "I nod. We should go."."""
    said = read_line(re.sub(r"(?<!\w)'([^']{12,})'", r"\1", speech)).speech
    said = re.sub(r"\s*['\u2019]\s*\.?$", "", said)
    # "With a careful gaze." is how it was said and no part of it.
    return re.sub(r"(?:^|(?<=[.!?] ))With (?:a|an|my) [^,.!?]*\.\s*", "", said).strip()


def _name(who: str) -> str:
    """The ways a page can write who this is, as a pattern."""
    ways = {who, who.split()[0], kinds.head(who)} - {"the", "one"}
    return rf"(?:{'|'.join(re.escape(x) for x in sorted(ways, key=len, reverse=True))})\b"


def own_words(who: str, note: str) -> str:
    """What the page prints as said by them: "Go home." of '"Go home," the man says.', or of
    '"Go home."'. #2577, #2585."""
    hit = re.match(r'["\u201c]([^"\u201c\u201d]+)["\u201d]\s+([^"\u201c\u201d]+?)'
                   r'((?:\s*["\u201c][^"\u201c\u201d]+["\u201d])*)\s*$', note)
    if whole := re.fullmatch(r'\s*["\u201c]([^"\u201c\u201d]+)["\u201d]\s*', note):
        return whole[1].strip()
    if not hit or not re.match(rf"(?:(?:the )?{_name(who)}|(?:he|she|they)\b)", hit[2], re.I):
        return ""
    more = re.findall(r'["\u201c]([^"\u201c\u201d]+)["\u201d]', hit[3])
    said = (hit[1], *more)
    # "Go home," he says, "and stay there." is one sentence when it goes on in small letters.
    return " ".join(x if x[-1] in ".!?" or after[:1].islower() else x.rstrip(" ,") + "."
                    for x, after in zip(said, (*more, ""), strict=True))


#: The page speaking to the DM or to the players, and nobody in the scene.
_TOLD = re.compile(
    r"\b(?:he|she|they|the \w+) (?:\w+ly )?(?:introduces?|comments?|explains?|offers?|promises?)\b"
    r"|\byou are (?:given|told|promised|offered|asked)\b", re.I)


def staged(note: str) -> bool:
    """Is it a direction, as "He introduces himself."? Then it is told and never said. #2577."""
    return bool(_TOLD.search(note))


#: The page telling the DM what somebody is up to. They would never say it.
_SCHEMES = re.compile(
    r"\b(?:secretly|in secret|in truth|in reality|pretend\w*|pretext|feign\w*|deceiv\w*|"
    r"decept\w*|disguis\w*|betray\w*|double-cross\w*|ambush\w*|lure[sd]?|luring|"
    r"tricks? (?:the|them|him|her)|tricking|false sense|bluff(?:s|ing)|"
    r"lies (?:about|to)|(?:is|are) lying|"
    r"(?:eager|hopes?|plans?|intends?|means|wants?|waits?|tries|trying|schem\w+|plots?|aims?) to "
    r"(?:\w+ly )?(?:dispose|kill|murder|attack|slay|capture|rob|steal|trap|sacrifice|enslave|"
    r"destroy|get rid)|"
    r"does(?: not|n't|n\u2019t) (?:want|intend|let) (?:\w+ ){0,3}"
    r"(?:know|learn|find out|discover))\b",
    re.I)


def schemes(note: str) -> bool:
    """Is it what somebody hides, in words nobody listed as hidden? #2638.

    A line of the page about somebody there, read out by the one it gives away.
    """
    return bool(_SCHEMES.search(note))


_PROMISES = re.compile(
    r"\b(?:can|could|might|may|will|is (?:able|willing|happy) to)\b (?:\w+ly )?(?:also )?"
    r"(?:describe|tell|explain|share|reveal|give|offer|provide|answer|have (?:some|a few|any))\b"
    r"(?!.*\bthat\b)", re.I)


def only_promises(note: str) -> bool:
    """"She can describe his room to you." There is something to tell, and not what. #2640."""
    lines = _sentences(note if note[-1:] in ".!?" else f"{note}.")
    return bool(lines) and all(_PROMISES.search(x) for x in lines)


def by_their_name(who: str, note: str) -> str:
    """A page's sentence that starts "He" or "She" with the name in that place. #2640."""
    note = re.sub(r"^(?:He|She)(?:'s|\u2019s) (?=\w+(?:ed|en|ard|one|een|ade|old|ost)\b)",
                  f"{begins(who)} has ", note)
    note = re.sub(r"^(?:He|She)(?:'s|\u2019s)\b", f"{begins(who)} is", note)
    note = re.sub(r"^(?:He|She)\b", begins(who), note)
    return re.sub(r"^(?:His|Her)\b", f"{begins(who)}'s", note)


def about_them(who: str, note: str) -> bool:
    """Does a page's sentence speak of them? Then nobody can tell it as news. #2577.

    "The innkeeper tells you this: The innkeeper owns the place." Nor a "He owns the place."
    """
    return staged(note) or bool(re.match(r"(?:he|she)\b", note, re.I)
                                or re.search(rf"\b{_name(who)}", note, re.I))


def begins(who: str) -> str:
    """The name at the head of a sentence: "The guard"."""
    return who[:1].upper() + who[1:]


def shown(who: str, does: str, says: str) -> str:
    """One person's line as the player reads it."""
    who = begins(who)
    if says and does:
        return f'{who} {does}. "{says}"'
    return f'{who} says, "{says}"' if says else f"{who} {does}."


def told_it(note: str, says: str) -> bool:
    """Does what they said have the news in it? Half of the words that matter."""
    want = {w[:5] for w in _roots(note)}
    return len(want & {w[:5] for w in _roots(says)}) >= 0.5 * len(want)


def did(does: str, before: str) -> bool:
    """Have they done this already? Told apart by the words that matter."""
    now = _roots(does)
    return any(len(now & _roots(x)) >= max(2, 0.6 * len(now))
               for x in re.findall(r"[^.!?\n]+", before))


def named_in(text: str, names: Sequence[str]) -> str:
    """The one person a player's line is about or put to, or `""`.

    Somebody with no name is meant by what they are: "the old man by the door" by "man".
    """
    hit = [n for n in names if any(
        re.search(rf"\b{re.escape(part)}\b", text, re.I)
        for part in ((n, *(x for x in n.split() if x[0].isupper())) if n[:1].isupper()
                     else (kinds.head(n),)) if len(part) > 2)]
    return hit[0] if len(hit) == 1 else ""
