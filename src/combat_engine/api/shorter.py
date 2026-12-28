"""A card's sentence about being in a zone, cut to a game term. #2332.

Camille, 2026-12-27: *"I'd rather have bulleted game terms like "provides partial cover",
"difficult terrain"."*

**A sentence is cut only when every word of it is understood.** Each pattern here takes the
whole line: who it is about, when, and what comes of it. Whatever has a word more is told
as printed. So nothing on a card is lost, and a pattern that is wrong shows as a sentence.
"""

from __future__ import annotations

import re

#: Being there: "in the zone", "while entirely within it", "there".
_PLACE = r"(?:zone|aura|area|wall|cloud|burst|blast)(?:'s (?:area|space|squares))?"
_IT = rf"(?:(?:the|this|that|its|your|an?) (?:[\w-]+ )?{_PLACE}|it)"
_IN = rf"(?:(?:in|within|inside|with in) (?:the squares? (?:in|of) )?{_IT}|there)"
_WHO = (
    r"(?P<who>(?:(?:you|your companion|(?:the|any|each|every|an?|all|your|other|its|his|her)) )?"
    r"(?:and )?(?:(?:any|each|every|an?|all|your|other|of your|its|his|her) )*"
    r"(?:(?:bloodied|living|marked|undead|prone|other|dying|flying|non[\w-]+) )*"
    r"(?:enem(?:y|ies)|all(?:y|ies)|creatures?)"
    r"(?: (?:or|and) (?:(?:any|each|every|an?|all|your) )?"
    r"(?:enem(?:y|ies)|all(?:y|ies)))?|you)"
    r"(?P<but>(?:,? (?:other than|except(?: for)?) (?:(?!is |are |takes? |that |who |gains? |who's)"
    r"[\w'-]+ ?){1,4}?)?)")
_TURN = r"(?:(?:its|their|his|her|his or her|a) )turns?"
_MOVES = rf"(?:(?:willingly |voluntarily )?(?:enters?|moves? into)(?: {_IT})?)"
_TURNS = (rf"(?:starts?|begins?|ends?)(?: or (?:starts?|begins?|ends?))? {_TURN}")
_WHEN = (rf"(?P<when>{_MOVES}(?:(?:,| or)(?: that| who)? (?:{_TURNS}|{_MOVES}))?|{_TURNS}"
         rf"(?: or(?: that| who)? {_MOVES})?|(?:willingly )?leaves?(?: {_IT})?)(?: {_IN})?")
_IT_IS = r"(?:it|he|she|they|the (?:creature|enemy|ally|target)|that (?:creature|enemy|ally))"

_ENTERING = re.compile(rf"{_WHO} (?:that|who|which) {_WHEN},? (?P<what>.+)", re.I)
_WHENEVER = re.compile(rf"(?:when|whenever|if) {_WHO} {_WHEN}, {_IT_IS} (?P<what>.+)", re.I)
_WHILE = re.compile(rf"while (?:entirely |completely )?{_IN},? {_WHO} (?P<what>.+)", re.I)
_BEING = re.compile(rf"{_WHO} (?:(?:that|who) (?:is|are) |while |entirely |completely )?{_IN} "
                    r"(?P<what>.+)", re.I)
_LATER = re.compile(rf"{_WHO} (?P<what>.+?),? (?:while|when|as long as)"
                    r"(?: (?:it|he|she|they|you) (?:is|are))? "
                    rf"(?:entirely |completely )?{_IN}", re.I)
_LAST = re.compile(rf"{_WHO} (?P<what>(?:can't|cannot|has|have|grants?|takes?|gains?) .+) {_IN}",
                   re.I)

_LINES = (
    (re.compile(r"(?:you activate an? )?aura (\d+)(?: that lasts .+)?", re.I), r"Aura \1"),
    (re.compile(rf"(?:when(?:ever)? (?:you|the target|it) moves?, )?{_IT} moves with "
                r"(you|the target|it)\b(?:,? (?:and )?remain(?:ing|s) centered on .+)?", re.I),
     r"Moves with \1"),
    (re.compile(rf"(?:once per (round|turn), )?(?:(?:as )?an? (move|minor|free|standard) action, )"
                rf"you can move {_IT} (?:up to )?(\d+ squares?)", re.I), "MOVED"),
    (re.compile(rf"you can move {_IT} (?:up to )?(\d+ squares?) as an? "
                r"(move|minor|free|standard) action", re.I), "MOVES"),
    (re.compile(r"(?:the (?:ground|squares?) (?:in|of) )?(?:all )?(?:squares (?:in|within) )?"
                rf"{_IT} (?:is|are) difficult terrain for ([^,]+)", re.I),
     r"Difficult terrain for \1"),
    (re.compile(rf"{_WHO} treats? (?:squares (?:in|within) )?{_IT} as difficult terrain", re.I),
     "ROUGH"),
    (re.compile(rf"(?:the (?:ground|squares?) (?:in|of) )?(?:(?:all )?squares (?:in|within) )?"
                rf"{_IT} (?:is|are|becomes?) difficult terrain(?: until [^,]+)?", re.I),
     "Difficult terrain"),
    (re.compile(rf"(?:squares (?:in|within) )?{_IT} (?:is|are) ((?:lightly|heavily|totally) "
                r"obscured)(?: (?:to|for) ([^,]+))?", re.I), "DIM"),
    (re.compile(rf"{_IT} blocks line of sight(?: (?:for|to) ([^,]+))?", re.I), "SIGHT"),
    (re.compile(rf"{_IT} provides (cover|partial cover|superior cover)(?: (?:to|for) ([^,]+))?",
                re.I), "COVER"),
)

#: What follows is no part of what happens to them, but more about who or where they are.
_MORE = re.compile(r"(?:that|who|which|while|when|or|and|at|by|adjacent|next|with|within|after|"
                   r"before|only|of|for|to|until|other|except|whose|during|on|in|from)\b|[,(]",
                   re.I)
_BLOODIED = re.compile(
    r"(while (?:(?:the|this|that) )?[\w' ]+ (?:is|are) bloodied), (.+)", re.I)
_BOTH = re.compile(rf"({_IT}) ((?:blocks|is|provides) [\w ]+?),? and (is|blocks|provides) (.+)",
                   re.I)
_PLAIN = str.maketrans({"\u2019": "'", "\u2212": "-", "\u2013": "-"})
_MANY = {"grants": "grant", "gains": "gain", "takes": "take", "has": "have", "is": "are",
         "does": "do", "treats": "treat", "loses": "lose", "deals": "deal", "makes": "make"}
_PLURAL = re.compile(rf"^({'|'.join(_MANY)})\b|(?<=\band )({'|'.join(_MANY)})\b")

#: Going there or taking a turn there, in as few words.
_ENDS = re.compile(r"\bends?\b", re.I)
_STARTS = re.compile(r"\b(?:starts?|begins?)\b", re.I)
_ENTERS = re.compile(r"\b(?:enters?|moves? into)\b", re.I)


def _when(words: str) -> str:
    """"enters the zone or ends its turn" -> "Enter or end turn here"."""
    willing = "willingly " if re.search(r"willingly|voluntarily", words, re.I) else ""
    if re.search(r"\bleaves?\b", words, re.I):
        return f"Leave {willing}".strip()
    does = [f"enter {willing}".strip()] if _ENTERS.search(words) else []
    if _STARTS.search(words):
        does.append("start turn")
    if _ENDS.search(words):
        does.append("end turn")
    said = " or ".join(does).replace("start turn or end turn", "start or end turn")
    return said[:1].upper() + said[1:] + ("" if said.startswith("enter") and len(does) == 1
                                          else " here")


def _who(who: str, but: str) -> str:
    """"any living enemy" -> "living enemies", "" for a plain creature."""
    said = re.sub(r"\b(?:any|each|every|an?|all|the|of)\b ?", "", who, flags=re.I).strip()
    said = re.sub(r"\benemy\b", "enemies", re.sub(r"\bally\b", "allies", said, flags=re.I),
                  flags=re.I)
    said = re.sub(r"\bcreature\b", "creatures", said, flags=re.I)
    said = said.lower()
    but = but.strip(" ,")
    return f"{said} {but}".strip() if but else "" if said == "creatures" else said


def _what(what: str) -> str:
    """"takes 5 fire damage" -> "5 fire damage"; "is slowed" -> "slowed"."""
    what = re.sub(r"^(?:also |then )", "", what)
    cut = re.sub(r"^takes? (?=(?:ongoing |an extra |extra )?(?:\d|(?:\w+ ){0,3}damage\b|damage\b))",
                 "", what)
    cut = re.sub(r"^takes? an? (-\d+) penalty to\b", r"\1 to", cut)
    cut = re.sub(r"^gains? an? (\+\d+)", r"\1", cut)
    return re.sub(r"(?:^(?:is|are|becomes?|has|have|gains?)|(?<=\band )is) "
                  r"(?=(?:slowed|dazed|stunned|weakened|blinded|deafened|immobilized|restrained|"
                  r"marked|dominated|helpless|vulnerable|resist|partial|concealment|total|"
                  r"superior|cover|vulnerability|resistance|insubstantial)\b)", "", cut)


def _numbers(text: str, mods: dict[str, int]) -> str:
    """"your Wisdom modifier" as the number it is for whoever laid the zone."""
    def worth(name: str) -> int | None:
        value = mods.get(name.lower())
        return value if value is not None and value >= 0 else None

    def add(m: re.Match) -> str:
        value = worth(m[1])
        return m[0] if value is None else f"+ {value}"

    def equal(m: re.Match) -> str:
        value = worth(m["ability"])
        return m[0] if value is None else (
            f"{value + int(m['more'] or 0)} {m['kind'] or ''}damage")

    text = re.sub(r"(?P<kind>(?:\w+ )??)damage equal to (?:(?P<more>\d+) \+ )?your "
                  r"(?P<ability>\w+) modifier\b(?! [+x])", equal, text)
    text = re.sub(r"\+ (?:your )?(\w+) modifier\b", add, text)
    return re.sub(r"(?<![d\d+-])(\d+) \+ (\d+)\b(?!d)", lambda m: str(int(m[1]) + int(m[2])), text)


def term(line: str, mods: dict[str, int] | None = None, whose: str = "") -> str:
    """The line as a game term, or as it stands. `whose` goes before "enemies" and "allies":
    a monster's enemies are the heroes."""
    if m := _BLOODIED.fullmatch(line):
        inner = term(m[2], mods, whose)
        return line if inner == m[2] else f"{inner} ({m[1][:1].lower()}{m[1][1:]})"
    plain = re.sub(r"^In addition, ", "", line).translate(_PLAIN).strip()
    plain = _numbers(plain, mods or {})
    for pattern, short in _LINES:
        if not (m := pattern.fullmatch(plain)):
            continue
        if short == "MOVED":
            once = f", once a {m[1]}" if m[1] else ""
            return f"Can be moved {m[3]} ({m[2]} action{once})"
        if short == "MOVES":
            return f"Can be moved {m[1]} ({m[2]} action)"
        if short == "ROUGH":
            who = _who(m["who"], m["but"])
            return f"Difficult terrain{f' for {who}' if who else ''}"
        if short in ("DIM", "SIGHT", "COVER"):
            said = "Blocks line of sight" if short == "SIGHT" else (
                f"Provides {m[1]}" if short == "COVER" else m[1][:1].upper() + m[1][1:].lower())
            whom = m[1] if short == "SIGHT" else m[2]
            return f"{said} for {whom}" if whom else said
        return m.expand(short)
    for pattern in (_ENTERING, _WHENEVER, _WHILE, _BEING, _LATER, _LAST):
        if m := pattern.fullmatch(plain):
            if _MORE.match(m["what"]):
                continue
            who = re.sub(r"^((?:bloodied |living |marked )*)(enemies|allies)\b",
                         rf"{whose}\1\2", _who(m["who"], m["but"]))
            what = _what(re.sub(rf",? while (?:it|he|she|they) (?:is|are) {_IN}$", "", m["what"]))
            if "when" in m.groupdict():
                return f"{_when(m['when'])}{f' ({who})' if who else ''}: {what}"
            who = who or "creatures"
            what = _PLURAL.sub(lambda m: _MANY[m[1] or m[2]], what)
            return f"{who[:1].upper()}{who[1:]}: {what}"
    return line


def cut(line: str, mods: dict[str, int] | None = None, whose: str = "") -> list[str]:
    """The line's terms. One that gives the ground two things to be gives two."""
    if m := _BOTH.fullmatch(line):
        two = [f"{m[1]} {m[2]}", f"{m[1]} {m[3]} {m[4]}"]
        short = [term(one, mods, whose) for one in two]
        if all(new != old for new, old in zip(short, two, strict=True)):
            return short
    return [term(line, mods, whose)]
