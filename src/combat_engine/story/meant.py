"""Whom a typed line is meant for: somebody there, a friend, nobody, or a deed. #2638.

`heard` settles what a rule can. People put the rest in too many ways: "On my signal. The
signal is me punching him" names nobody. So the model is asked twice, for one letter, and
how sure it is counts and not only what it says. It leans one way on some lines however the
question is put, so what can be seen in the line itself weighs in.

On 150 lines written by somebody who had not seen this, and read only afterwards: people
there 57 of 60, deeds 25 of 30, looks 21 of 30, friends 23 of 30. The weights are the
best of 144 tried on 420 other lines. An agent wrote all of them, and no player typed any.
"""

from __future__ import annotations

import math
import re
from collections.abc import Collection

from . import llm

#: Measured as they stand. Verbatim literals.
_WHICH = """\
You sort lines typed by a player in a role-playing game. The player's hero travels with a group \
of friends. Other people are in the scene too.

D = a deed. The hero does something: climbs, takes, gives, breaks, hides, casts, sits down.
N = noticing. The hero looks, listens, smells or touches, or wonders what something in front of \
them is.
S = said to somebody in the scene. A question they could answer, news, an offer, a threat, a \
promise, an answer. It may be about a third person, or about the hero's friends: "we are five".
F = said to the hero's own friends. A plan, a warning, a worry or a joke that the people in the \
scene are not meant to hear, or a request for help from the group.

Answer with one letter."""

_ALOUD = """\
You sort lines typed by a player in a role-playing game. The player's hero travels with a group \
of friends. Other people are in the scene too.

First: is anything said aloud? If the hero only does something, it is D. If the hero only \
looks, listens, smells, touches or wonders, it is N.
If something is said: may the people in the scene hear it? If they may, it is S. If it is for \
the friends alone, it is F.

Answer with one letter."""

_LINE = """\
THE SCENE: {scene}
PEOPLE IN THE SCENE: {people}
THE LINE: {line}"""

#: Ours, every word. Where, who is there, the line, the answer.
_SHOWN = (
    ("A farmyard at dusk.", "a farmer called Brann", "he's hiding something, i can tell", "F"),
    ("A farmyard at dusk.", "a farmer called Brann", "had any trouble with wolves lately?", "S"),
    ("A farmyard at dusk.", "a farmer called Brann",
     "I look into the barn. is that blood on the straw?", "N"),
    ("A farmyard at dusk.", "a farmer called Brann", "I vault the fence and grab the reins", "D"),
    ("A farmyard at dusk.", "a farmer called Brann", "we only need the barn for one night", "S"),
    ("A mountain hut.", "a hunter called Ysolt; her old dog", "ok who's carrying the rope", "F"),
    ("A mountain hut.", "a hunter called Ysolt; her old dog",
     "I offer her some of our bread and ask about the pass", "S"),
    ("A mountain hut.", "a hunter called Ysolt; her old dog",
     "whats that scratching under the floor", "N"),
    ("A mountain hut.", "a hunter called Ysolt; her old dog", "bar the door with the bench", "D"),
    ("A mountain hut.", "a hunter called Ysolt; her old dog", "is the dog always this quiet", "S"),
    ("A mountain hut.", "a hunter called Ysolt; her old dog",
     "she knows more than she's saying. keep her talking", "F"),
    ("A harbour office.", "a clerk called Pell; a sailor asleep on a bench",
     "we take the blue ship, not the red one. too many guards on the red one", "F"),
    ("A harbour office.", "a clerk called Pell; a sailor asleep on a bench",
     "Three berths for tomorrow, please.", "S"),
    ("A harbour office.", "a clerk called Pell; a sailor asleep on a bench",
     "hmm. smells like something burnt in here", "N"),
    ("A harbour office.", "a clerk called Pell; a sailor asleep on a bench",
     "slip the key off the hook while he writes", "D"),
    ("A harbour office.", "a clerk called Pell; a sailor asleep on a bench",
     "what's his story? does he sleep here every day", "S"),
    ("A harbour office.", "a clerk called Pell; a sailor asleep on a bench",
     "I nudge the cleric and tell her to keep a straight face", "F"),
    ("A harbour office.", "a clerk called Pell; a sailor asleep on a bench",
     "that's daylight robbery, make it ten", "S"),
    ("A harbour office.", "a clerk called Pell; a sailor asleep on a bench",
     "if this goes wrong we run, agreed?", "F"),
)
FRIENDS, THEM, NOBODY, DEED = "friends", "them", "nobody", "deed"
_LETTERS = {"F": FRIENDS, "S": THEM, "N": NOBODY, "D": DEED}
#: What each question's odds weigh beside the signs. It is too sure of itself.
_WEIGH = ((_WHICH, .35), (_ALOUD, .15))
#: With more than this for a deed it isn't handed to a friend: the hero does it.
_MAY_BE_A_DEED = .2

_YOU = re.compile(r"\b(?:you|your|yours|ya|u|ur|youre|ye)\b", re.I)
_ONE_OF_US = (
    r"\b(?:one|some|any|which|either|all) of (?:you|us)\b|\byou (?:guys|lot|all|two)\b|"
    r"(?:^|[.,!?] )\W*(?:ok |right |so )?who(?:'s|s| is)? (?:got|has|wants|going|here|can)\b|"
    r"\b(?:anyone|anybody)(?: else)? (?:got|want|know|get)|\bwhoever\b|\bsomeone quiet\b|"
    r"\bour (?:healer|wizard|cleric|rogue)\b")
_ABOUT = re.compile(
    r"\b(?:he|him|his|she|her|hers|he's|she's|hes|shes|these (?:two|people)|"
    r"this (?:guy|one|lot)|that (?:guy|one)|the old (?:man|woman))\b", re.I)
_LOOKS = re.compile(
    r"^\W*(?:i )?(?:\w+ly )?(?:look|listen|smell|sniff|touch|feel|peer|peek|run my|crouch|watch|"
    r"squint|poke|tap|examine|inspect|study|hold|lift|pick)", re.I)
_LOW = re.compile(r"\b(?:whisper|mutter|murmur|psst|under my breath)\b", re.I)
_US = re.compile(r"\b(?:we|us|our|we're|let's|lets)\b", re.I)
_ASKING = re.compile(
    r"\?|^\W*(?:what|whats|who|whos|where|why|how|is|are|does|do|can|did|was|were|any|could|"
    r"should)\b|\b(?:wonder|any|anything)\b", re.I)
_OTHERS = re.compile(
    r"\b(?:the others|the rest of|everyone|everybody|the group|the party)\b", re.I)
_WARNS = re.compile(
    r"^\W*(?:don'?t|dont|keep|stay|nobody|no one|hands on|eyes|watch|smile|let'?s|lets|if|when|"
    r"on my)\b", re.I)
_SIR = re.compile(
    r"(?:, ?(?:friend|sir|miss|madam|kid|lad|mister|old timer|father|sister|my lord|my lady)\b)|"
    r"^\W*(?:hey|excuse me|oi|good (?:day|evening|morning))\b", re.I)
_WANTS_TO_KNOW = re.compile(
    r"\?|^\W*(?:what|where|why|how|is there|did|does|when)\b", re.I)


def signs(line: str, people: Collection[str], friends: Collection[str]) -> dict[str, float]:
    """What the line itself says for each of the three. 1 says nothing."""
    line = line.replace("\u2019", "'")
    f = s = n = 1.0
    there = [re.escape(w) for p in people for w in re.findall(r"\b[A-Z][a-z]{2,}", p)]
    ours = "|".join(re.escape(x.split()[0]) for x in friends if x)
    group = re.search(_ONE_OF_US + (rf"|\b(?:{ours})\b" if ours else ""), line, re.I)
    you, about = _YOU.search(line), _ABOUT.search(line)
    others, asking = _OTHERS.search(line), _ASKING.search(line)
    if group:
        f *= 8
    elif you:
        n *= .1
        s *= 3 if about else 6
    elif about and len(people) < 3:
        s *= .3
    if any(re.search(rf"(?:^\W*|, ?|\bask |\bto )(?:\w+ )?{w}\b", line, re.I) for w in there):
        s *= 4
    if _LOOKS.match(line):
        n *= 4
    elif not asking:
        n *= .1
    if _LOW.search(line) and not any(re.search(w, line, re.I) for w in there):
        f *= 3
    if _US.search(line) and "?" not in line:
        f *= 2
    if re.search(r"\b(?:ask|tell|offer|say to|hand|give)\b.*\b(?:"
                 + "|".join([*there, "zz"]) + r"|the \w+)\b", line):
        s *= 3
    if others:
        f *= 4
    if _WARNS.match(line) and not you:
        f *= 2.5
    if _SIR.search(line):
        s *= 4
    if about and not asking:
        f *= 2
    if re.search(r"\b(?:ask|tell) (?:him|her|them)\b", line, re.I):
        s, n = s * 6, n * .2
    if _WANTS_TO_KNOW.search(line) and not (about or group or others or _US.search(line)):
        f *= .3
    return {"F": f, "S": s, "N": n}


def whom(role: llm.Role, line: str, scene: str, people: Collection[str],
         friends: Collection[str]) -> str:
    """`FRIENDS`, `THEM`, `NOBODY` or `DEED`; `""` when the model gave no answer."""
    def put(at: str, who: str, said: str) -> str:
        return _LINE.format(scene=at[:600], people=who, line=said)

    total = {"D": 0.0} | {
        k: math.log(v) for k, v in signs(line, people, friends).items()}
    deed = 0.0
    for question, weight in _WEIGH:
        messages = [{"role": "system", "content": question}]
        for at, who, said, letter in _SHOWN:
            messages += [{"role": "user", "content": put(at, who, said)},
                         {"role": "assistant", "content": letter}]
        messages.append({"role": "user", "content": put(scene, "; ".join(people), line)})
        odds = llm.odds(role, messages, tuple(_LETTERS))
        if not odds:
            return ""
        deed = max(deed, odds["D"])
        for letter in total:
            total[letter] += math.log(odds[letter]) * weight
    best = _LETTERS[max(total, key=lambda k: total[k])]
    return DEED if best == FRIENDS and deed > _MAY_BE_A_DEED else best
