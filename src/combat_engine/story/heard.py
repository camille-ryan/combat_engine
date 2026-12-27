"""What a player typed: something said, something done, or both. #2352.

The page has one box, and a line out of it was always taken as speech, so
"follow him and let him speak" came back as a quote. By rule and with no model:
the page shows the reading before the DM answers, and one press turns it round.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from combat_engine.engine.skills import SKILLS


@dataclass(frozen=True)
class Heard:
    """The two halves of a line, in the player's own words. Either may be empty."""

    speech: str = ""
    doing: str = ""


_QUOTE = re.compile(r'["\u201c]([^"\u201c\u201d]+)["\u201d]?')
_STARS = re.compile(r"\*+([^*]+)\*+")
#: Passing on what is said: "I tell her we will help" is speech.
_TOLD = (r"(?:say|tell|ask|warn|explain|answer|reply|greet|thank|beg|demand|swear|insist|"
         r"shout|yell|whisper|mutter|call out|call|add|admit|suggest|propose|mention|"
         r"introduce|promise|inform|remind|assure|apologi[sz]e|inquire|enquire|lie|joke|"
         r"compliment|persuade|convince|order|agree|refuse|accept|offer|congratulate|"
         r"growl|hiss|murmur|cry|plead|announce|declare|question|wonder aloud)")
_WHO = r"(?:I|we|he|she|they|you|[A-Z][\w'-]+(?: [A-Z][\w'-]+)?)"
_LY = r"(?:\w+ly |then |just |also |quietly |softly )*"
_TELLS = re.compile(rf"(?:(?i:and|then|,)\s+)*(?:(?i:{_WHO})\s+)?(?i:{_LY}{_TOLD}(?:s|es)?)\b"
                    r"(?! nothing\b)")
#: What only says who is speaking, beside quoted words: "and I say to him,".
_SAYS = (rf"(?:(?i:and|then|but|while|as)\s+)*(?:(?i:I|we|he|she|they)\s+|[A-Z][\w'-]+\s+)?"
         rf"(?i:{_LY}{_TOLD}(?:s|es|ing)?)\b(?:\s+(?:to\s+|at\s+)?(?:him|her|them|it|"
         r"everyone|everybody|the \w+|[A-Z]\w+))?(?:\s+\w+ly)?")
_LEAD = re.compile(rf"[\s,;:.-]*{_SAYS}[\s,;:.-]*$|^[\s,;:.-]*{_SAYS}\s*[,.;]")

#: "I think", "we came": what somebody says about themselves, not a thing they do.
_STATES = frozenset((  # noqa: SIM905
    "am was were are is will would can could cannot can't cant won't wont shall should may "
    "might must do don't dont did didn't didnt have haven't havent had has think know knew "
    "want wanted need hope believe swear like love hate trust mean meant understand remember "
    "doubt guess suppose reckon see saw hear heard owe live work worked wish prefer fear feel "
    "bet came come went met lost found seek serve care expect imagine figure thought said told "
    "never always only once used got gotta still really 'm 'll 've 'd").split())
#: Something a player tells their own hero to do. A bare line that starts with
#: anything else is speech.
_DEEDS = frozenset((  # noqa: SIM905
    "follow look listen sit stand search open close shut take grab pick put place drop draw "
    "sheathe walk run go move step climb jump crawl sneak creep hide wait watch keep check "
    "examine inspect study read touch push pull lift carry throw toss light douse extinguish "
    "knock kneel bow nod shake shrug smile frown laugh wink wave point pour drink eat sip "
    "give hand slide pay slip steal pocket try attempt pretend act let leave enter approach "
    "return head turn lean rest sleep block bar break kick smash hit punch attack shoot cast "
    "pray heal bandage tie untie cut dig swim ride feed pet stroke play sing dance hum whistle "
    "count compare think stay remain back join help lead guide show scan peer glance stare "
    "glare sniff smell taste feel press squeeze hug kiss comfort ignore avoid distract lock "
    "unlock pry force use wear remove hold raise lower set lay lie wipe clean wash write sketch "
    "copy gather collect hunt track scout circle flank guard ready prepare perch lurk stroll "
    "wander explore investigate observe consider do continue stop start begin finish tap rap "
    "cover wrap reach duck dodge fold cross roll flip spin offer trade buy sell order").split())
#: Bare orders that are said to somebody, whatever they start with.
_TO_THEM = re.compile(
    r"^(?:wait|stop|hold on|hold it|go away|go on|get out|back off|come (?:here|in|on|back|"
    r"with)|stay (?:back|there|here|calm|away|out)|leave (?:it|him|her|them|us|me)(?: alone| "
    r"be)?|look out|watch out|run|calm down|do(?:n't| not)|take care|keep (?:quiet|talking|"
    r"going|your)|start (?:talking|from)|let (?:me|us|go)|stand (?:back|down|aside)|"
    r"drop (?:it|the act)|shut up|sit down|move)[.!]*$", re.I)
_ASKS = re.compile(
    r"^(?:who|whose|what|which|where|when|why|how|is|are|was|were|has|have|do|does|did|"
    r"can|could|will|would|should|may|any\w*)\b", re.I)
_US = re.compile(r"\b(?:me|us|you|your|yours|ya|u)\b", re.I)
#: A name at the end, or in the middle, that the line is spoken to.
_CALLED = re.compile(r",\s*(?:[A-Z][\w'-]+|friend|sir|madam|my \w+)\s*(?:[,.!?]|$)")
_HARK = re.compile(r"(?:listen|look|see|wait|stop|hold on)(?: here)?\s*(?:,|$)", re.I)
_FIRST = re.compile(r"^(?:(?:ok|okay|then|so|and|now|well|first|but)[,\s]+)*", re.I)


def _is_done(part: str) -> bool:
    """Is this clause something the hero does, and not something they say?"""
    line = _FIRST.sub("", part.replace("\u2019", "'").strip())
    if not line or line.endswith("?") or _TELLS.match(line) or _HARK.match(line):
        return False
    words = re.findall(r"[\w']+", line)
    if not words:
        return False
    first = words[0].lower()
    rest = [w for w in words[1:] if not (w.endswith("ly") and len(w) > 4)]
    verb = rest[0].lower() if rest else ""
    if first in ("i", "we"):
        return bool(verb) and verb not in _STATES and not (
            verb.endswith("ed") and verb not in _DEEDS) and "'" not in verb
    if _ASKS.match(line) and first not in _DEEDS:
        return False
    if first in ("he", "she", "they") or (
            words[0][:1].isupper() and first not in _DEEDS and verb):
        # "Helgrun nods": the one who does it, then the verb.
        bare = {verb, verb.removesuffix("s"), verb.removesuffix("es"),
                verb.removesuffix("ies") + "y"}
        return verb.endswith("s") and not bare & _STATES
    if first not in _DEEDS or _TO_THEM.match(line):
        return False
    return not _US.search(line) and not _CALLED.search(line)


def _parts(line: str) -> list[str]:
    """Sentences, and the places inside one where a deed meets words said."""
    out = []
    for piece in re.findall(r"[^.!?\n]+[.!?]*", line):
        cut = re.split(
            rf"\s*(?:,\s*(?:and\s+|then\s+)*|\band then\s+|\band\s+|\bthen\s+|\s-+\s)"
            rf"(?=(?:(?:I|we|he|she)\s+)?{_LY}{_TOLD}(?:s|es)?\b(?! nothing))"
            r"|\s*(?:,\s*(?:and\s+|then\s+)*|\band then\s+|\band\s+|\bthen\s+|\s-+\s)"
            r"(?=I\s+(?!am\b|will\b|would\b|can\b))"
            rf"|\s*,\s*(?={_ASKS.pattern[1:]}[^,]*\?$)", piece, flags=re.I)
        out += [c for c in cut if c and c.strip()]
    return out


def _tidy(parts: list[str]) -> str:
    return " ".join(" ".join(parts).split()).strip(" ,;:-")


def read_line(line: str) -> Heard:
    """Sort a typed line into what is said and what is done."""
    line = " ".join(line.split())
    if not line:
        return Heard()
    marked, rule = (_QUOTE, True) if _QUOTE.search(line) else (_STARS, False)
    if inside := [m.strip() for m in marked.findall(line) if m.strip()]:
        outside = [x for x in marked.sub("\n", line).split("\n")]
        if rule:
            outside = [_LEAD.sub("", x) for x in outside]
        left = _FIRST.sub("", _tidy([x for x in outside if re.search(r"\w", x)]))
        within = _tidy(inside)
        return Heard(within, left) if rule else Heard(left, within)
    parts = _parts(line)
    done = [_is_done(p) for p in parts]
    if len(set(done)) == 1:
        return Heard("", line) if done[0] else Heard(line, "")
    # A clause after a deed goes on with it unless it is words passed on.
    return Heard(_tidy([p for p, d in zip(parts, done, strict=True) if not d]),
                 _tidy([p for p, d in zip(parts, done, strict=True) if d]))


#: What older and newer rules call a skill of ours, for a player who learnt those.
_ALSO = {"survival": "nature", "hide": "stealth", "sneak": "stealth",
         "move silently": "stealth", "spot": "perception", "listen": "perception",
         "search": "perception", "sense motive": "insight", "persuasion": "diplomacy",
         "deception": "bluff", "intimidation": "intimidate", "medicine": "heal",
         "sleight of hand": "thievery", "investigation": "perception"}
_SKILL = "|".join(sorted((*SKILLS, *_ALSO), key=len, reverse=True))
_NAMED = re.compile(
    rf"^(?:i )?(?:(?:use|try|roll|with|make an?|do an?) )?(?:my |his |her |their )?"
    rf"(?P<a>{_SKILL})(?: check| roll)?[.!?]*$"
    rf"|\b(?:use|using|try|roll|rolling) (?:my |his |her |their )(?P<b>{_SKILL})\b"
    rf"|\b(?P<c>{_SKILL}) (?:check|roll)\b", re.I)


def skill_named(line: str) -> str:
    """The skill a player calls by name, or `""`. #2365.

    Only as the whole line or as a check: "tell me the history of this place" is not
    a try at History, and a try can cost something.
    """
    found = _NAMED.search(" ".join(line.split()))
    said = next((x for x in found.groups() if x), "").lower() if found else ""
    return _ALSO.get(said, said)


#: What may still follow. A name may not: "what are our options, captain?" is to them.
_END = (r"(?:,? (?:here|now|next|then|again|exactly|please|dm|gm|at this point|right now|"
        r"in here|for this|with this|in this (?:challenge|scene)))*\s*[.!?]*$")
_HINT = re.compile(
    r"^(?:(?:can|could|may) (?:i|we) (?:have|get) )?(?:a |any |some )?(?:hint|clue|tip|"
    r"idea|suggestion)s?\b(?: please)?[.!?]*$"
    r"|\bwhat (?:else )?(?:can|could|should|might|do) (?:i|we)\b (?:\w+ )?(?:try|do|use)\b"
    r"(?! (?:for|to|with|about) )|\b(?:what|which) skills?\b"
    r"|\b(?:give|need|want) (?:me |us )?(?:a |some )?(?:hint|tip)s?\b"
    r"|\bwhat(?:'s| is| are|'re)? (?:all )?(?:my|our|the) (?:other |possible |best )?"
    rf"(?:options?|choices?){_END}"
    r"|^(?:so |ok |and )?(?:what|which|any) (?:other |else )?(?:options|choices)"
    rf"(?: (?:do|have|are|can) (?:i|we|there)(?: (?:have|got|try|left))?)?{_END}"
    rf"|\bdo (?:i|we) have (?:any )?(?:other |more )?(?:options|choices)(?: left)?{_END}"
    r"|\bhow (?:do|can|could|should|would|are) (?:i|we) (?:supposed to |meant to |even )?"
    r"(?:do|solve|beat|win|approach|tackle|handle|start|go about|get past|get through)"
    rf"(?: (?:this|it|that))?{_END}"
    rf"|\bis there (?:anything|something) (?:else )?(?:i|we) (?:can|could) (?:do|try){_END}"
    r"|\b(?:don't|dont|do not|not sure|no idea|unsure) (?:know )?what (?:else )?"
    rf"(?:to (?:do|try)|(?:i|we) (?:can|could|should) (?:do|try)){_END}"
    rf"|^(?:so |ok |okay |and )?(?:now what|what now|what next|i'?m stuck|we'?re stuck){_END}",
    re.I)


def asks_hint(line: str) -> bool:
    """Is the player asking the table what they could try, not somebody in the story?"""
    line = " ".join(re.sub(r"[()\[\]*]", " ", line.replace("\u2019", "'")).split())
    return bool(_HINT.search(line))
