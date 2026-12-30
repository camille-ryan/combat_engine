"""What a player typed: something said, something done, or both. #2352.

The page has one box, and a line out of it was always taken as speech, so
"follow him and let him speak" came back as a quote. By rule and with no model:
the page shows the reading before the DM answers, and one press turns it round.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Mapping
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

_FOR_NAME = re.compile(r"\b(?:ask|tell|(?:whisper|say|call|turn|nod|mutter|murmur|speak|lean over)"
                       r" (?:\w+ly )?to) ([A-Z][\w'-]+)\W*$")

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
    r"^(?:who|whose|whats?|wats|which|where|when|why|how|is|are|was|were|has|have|do|does|did|"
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
            # 'I whisper to Asel, "can you ...?"' is for Asel, and the words don't say so. #2638.
            to = next((m[1] for x in outside if (m := _FOR_NAME.search(x))), "")
            outside = [_LEAD.sub("", x) for x in outside]
        left = _FIRST.sub("", _tidy([x for x in outside if re.search(r"\w", x)]))
        within = _tidy(inside)
        if rule and to and not re.search(rf"\b{re.escape(to)}\b", within, re.I):
            within = f"{to}, {within}"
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
    rf"^(?:i )?(?:(?:use|try|roll|with|make an?|do an?) )?(?:my |your |his |her |their )?"
    rf"(?P<a>{_SKILL})(?: check| roll)?[.!?]*$"
    rf"|\b(?:use|using|try|roll|rolling) (?:my |your |his |her |their )(?P<b>{_SKILL})\b"
    rf"|\b(?P<c>{_SKILL}) (?:check|roll)\b", re.I)


def skill_named(line: str) -> str:
    """The skill a player calls by name, or `""`. #2365.

    Only as the whole line or as a check: "tell me the history of this place" is not
    a try at History, and a try can cost something.
    """
    found = _NAMED.search(" ".join(line.split()))
    said = next((x for x in found.groups() if x), "").lower() if found else ""
    return _ALSO.get(said, said)


def deed(line: str) -> str:
    """What a line says is done, without the skill it is put down to. #2377.

    "Athletics: run the walls (athletics)" is running the walls.
    """
    line = re.sub(rf"\(\s*(?:{_SKILL})(?: check| roll)?\s*\)", "", " ".join(line.split()),
                  flags=re.I)
    line = re.sub(rf"^\W*(?:{_SKILL})(?: check| roll)?\s*(?:[:-]+\s*|$)", "", line, flags=re.I)
    return line.strip(" ()")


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


#: Watching somebody, which is asked behind their back.
_WATCHES = (r"(?:keep(?:ing)? (?:(?:a|an|one|both|your|their) )?(?:\w+ )?(?:eyes?|watch|tabs)"
            r" (?:on|out for)|watch(?:ing)?(?: out for)?|eye|shadow|tail|follow(?:ing)?|"
            r"(?:stay|stick|keep|stand) (?:close|near)(?: (?:to|by))?|"
            r"(?:have|take) a (?:\w+ )?(?:look|peek) at|(?:look|peek|glance) (?:at|over)|"
            r"listen (?:in )?(?:on|to)|see (?:what|if|whether|where|who)|find out (?:what|if|"
            r"whether|where|who)|notice|read|size up|make sure)")


def behind_their_back(line: str, here: Collection[str]) -> bool:
    """Is what a companion is asked about somebody in the room, and not for them? #2433.

    One sentence, and nothing in it but the asking: "Good day to you. Asel, watch him"
    greets him as well, and is answered.
    """
    said = [x for x in re.findall(r"[^.!?]+", line) if re.search(r"\w", x)]
    words = {w.lower() for n in here for w in re.findall(r"\w{3,}", n)} - {
        "the", "and", "with", "his", "her", "for", "who", "has"}
    them = "|".join(("him", "her", "them", "he", "she", "they", "his", "their",
                     *map(re.escape, sorted(words))))
    return len(said) == 1 and bool(
        re.search(rf"\b{_WATCHES}\b.*\b(?:{them})\b", said[0], re.I))


@dataclass(frozen=True)
class Asked:
    """Companions a line is put to, by slot, and what they are asked to do. #2373."""

    who: tuple[int, ...]
    deed: str
    #: Put to one of the party, no matter which: "one of my friends". #2433.
    one: bool = False


_ANYBODY = (
    # "whoever's best with magic in our group", "the strongest of us". #2638.
    r"(?:(?:who(?:m)?ever(?:'s| is| of us is)?|(?:one|any|some)(?:one|body)?|who|"
    r"the (?:one|person)(?: who's| who is)?|the (?=\w+est\b|best\b|most\b))"
    r"(?: the)?(?: ?\w+){0,5}? (?:(?:in|of|from|among) (?:our|my|the) "
    r"(?:group|party|team|company|crew)\b(?! of)|(?:of|among) us\b)|"
    r"(?:any|some)(?:one|body)(?: else)?(?: here)?|(?:any|some|either|one|both|all)"
    r"(?: two| three)? of (?:you|us|them)(?: two| three| all| lot| guys)?|"
    r"(?:the |you )(?:others|rest(?: of you)?)|you (?:two|three|guys|lot)|"
    r"(?:(?:one|any|some) of )?my (?:friends|companions)|the party)(?! and I\b)")
#: One of the party, and nobody else who is listening.
_ONE_OF_OURS = re.compile(
    r"(?:one|any|some|either)(?:one|body)? of (?:us|(?P<you>you)|my (?:friends|companions))\b"
    r"|.* (?:in|of|from|among) (?:our|my|the) (?:group|party|team|company|crew)\b"
    r"|the \w+ of us\b", re.I)
#: Says outright that it is the party, whoever else is in the room. #2638.
_OURS = re.compile(r".*\b(?:us|my (?:friends|companions)|(?:in|of|from|among) (?:our|my|the) "
                   r"(?:group|party|team|company|crew))\b", re.I)
_PLEASE = (r"(?:(?:please|maybe|perhaps|try|tries|trying|attempt|go|goes|and|to|quickly|quietly|"
           r"just|also|\w+ly,?|ahead and|a go at|be so kind as to|be able to)\s+)*")
_MODAL = r"(?:can|could|would|will|might|may|should)"
_PUT_TO = (r"(?:ask|asks|tell|tells|have|has|get|gets|let|lets|send|want|need|order|urge|beg|"
           r"signals?|nudges?|pokes?|'d like|would like|(?:nod|turn|gesture|motion|signal|whisper|"
           r"call|look|point|say)s? (?:to|at|over to))")
#: Said to a companion, and still not a thing they are asked to try.
_NO_DEED = re.compile(
    r"(?:be|is|are|(?:have|has)(?! a (?:look|listen|peek|go|try))|had|"
    r"thinks?|mean|wants?|(?:show|talk) (?:me|us)|say|agree|come|if you|"
    r"tell (?:me|us)(?! (?:what|how|if|whether|where|who|which|when))|.*\btoo much|"
    r"(?:hold|take|carry|watch|mind) my|follow(?: (?:me|us|on|along|close)|$)|wait|"
    r"stay(?! (?:close|near) (?:to|by) (?!me\b|us\b))|stop|thanks?|sorry|look out|watch out|"
    r"stand|rest|hold on|hurry|keep up|leave|calm down|"
    r"knows?(?! (?:how|what|any|some|about|where|who|if|the|this|that)))\b", re.I)
#: Nothing to roll for, and still that one's part when the others are given theirs. #2380.
_THEIR_PART = re.compile(r"(?:be ready|have (?!you|we|they|to\b)|stay|stand|wait|hold|follow|"
                         r"watch|leave|come|stop|rest)\b", re.I)
#: "Asel, haggle with him": after a name and a comma any word is an order but these. #2380.
_NO_ORDER = re.compile(
    r"(?:\w+ed|\w+ing|\w+ly|says?|said|the|an?|this|that|these|those|it|its|it's|he|she|they|we|"
    r"I|I'\w+|you|your|my|our|his|her|their|not?|yes|yeah|ok|okay|and|or|but|if|so|for|with|in|on|"
    r"at|to|of|from|by|then|too|as|whatever|when|while|is|are|was|were|has|had|did|does|told|"
    r"went|came|got|saw|thought|knew|gave|took|made|great|good|nice|well|thanks?|sorry|\w+[^s]s"
    r")\b(?!')", re.I)
#: The player's own try, with somebody lending a hand.
_FOR_ME = re.compile(
    r"^(?:help|give) (?:me|us)\b"
    r"|^(?:cover|guard|follow|back|catch|boost|lift|carry|hold|pass|hand|watch|steady|support|"
    r"join|come with|protect) (?:me|us|my|your|this|that|it|the \w+)\b"
    r"(?=.*\b(?:me|my|I|I'?m|I'?ll|us)\b)"
    r"|^(?!keep).*\b(?:while|as|so|when|and) (?:I'?m|I'?ll|I|we)\b"
    r"|\b(?:behind|beside|with) (?:me|us)\b",
    re.I)
#: "watch the door while we talk": what the player is at then is no try of their own.
_AS_WE_TALK = re.compile(
    r"[,\s]+(?:while|as|when) (?:I|we)(?:'m|'re| am| are)? (?:(?:talk|speak|chat|listen|wait|"
    r"eat|rest|sleep)(?:ing)?|keep(?:ing)?|stand(?:ing)? guard|say|signal|nod|shout|yell|"
    r"give the)\b", re.I)
#: "while I'm talking to him, see if you can ...": theirs is what comes after.
_MEANWHILE = re.compile(
    r"^(?:(?:while|when|as) (?:I'?m|I|we)\b.*?(?:,\s*|\s(?=(?:see if )?you\b|see if\b))|"
    r"(?:while|when|as|once|after|before) [^,]+,\s*)", re.I)
_KNOWS = re.compile(r"(?:knows?|remembers?|recogni[sz]es?) (?:\w+thing|about|how|what|if)\b", re.I)
#: "the wizard in the tower" is some other wizard.
_WHICH_ONE = re.compile(r"(?:in|on|at|from|of|by|near|under|who|that|we|you met)\b", re.I)
#: Asked about themselves, which is talk.
_CHAT = re.compile(r"(?:\w+ )?(?:do|did|are|were|have|is) (?:you|he|she|they)\b"
                   r"(?! (?:see|hear|smell|spot|notice|know|recogni[sz]e|make (?:of|out)))", re.I)
_ON_THIS = re.compile(r"(?:is|are) (?:this|that|it|these|those|there)\b", re.I)
_ASKS_THEM = re.compile(r"(?:what|what's|whats|which|where)\b", re.I)
#: Spoken to by name, and then something put to them.
_TO_YOU = re.compile(r"(?:you|your|you're|what|what's|whats|how|where|who|which|do|does|did|is|"
                     r"are|any|got|think|know|remember|recogni[sz]e)\b", re.I)
#: Put to a room with people in it, these are for the people and not the party.
_FOR_THE_ROOM = re.compile(
    r"(?:tell|know|say|explain|help|show|point|direct|give|sell|let)\b", re.I)
_ORDERS = _DEEDS | frozenset((  # noqa: SIM905
    "see talk speak ask tell find figure work convince persuade calm handle deal translate "
    "decipher identify pick sneak spy sweep patrol bluff charm threaten scare jump break "
    "bash free rescue mend fix repair disarm trip decode recall analyse analyze "
    "eavesdrop have sweet loot recite perform patch stitch recognize recognise "
    "aim barricade blast blow brew build burn call chat chop conjure cook dispel dry fetch "
    "fill fire float forge freeze grapple grease hammer haul help hunt keep kill load mind "
    "muffle navigate negotiate pack peek pin plant poke question rig save scrape search secure "
    "saddle ready refill seal send signal sing slow smuggle sort spot stab stack string "
    "stuff swap swipe tackle test throw "
    "track trail trick uncover ward warm watch weigh wedge").split())
#: Shorthand a reader takes for the word.
_SHORT = {"u": "you", "ur": "your", "pls": "please", "plz": "please", "n": "and"}
_LIKE_THEM = {"elf": "elven", "dwarf": "dwarven"}


def _each(line: str, one: str, lead: str) -> list[str]:
    """A sentence cut where another companion is spoken to. #2380.

    "Asel, watch the door and Brin, pick the lock" is two requests, and read as one the
    second spoils the first. `one` and `lead` are `requests`' own patterns.
    """
    telling = re.match(rf"{lead}(?:I |we )", line, re.I) or re.match(
        rf"{lead}{_PUT_TO} {one}", line, re.I)
    # "climb up and tell Asel what you see" is all Brin's; "I tell Brin ... and tell Asel
    # to ..." is not.
    put = rf"(?:(?:I |we ){_PUT_TO} (?={one})" + (
        rf"|{_PUT_TO} (?={one}))" if telling else ")")
    cut = re.compile(
        r"(?:\s*[,;:\u2013\u2014]\s*|\s+-+\s+|\s+(?=(?:and|while|then|also)\b))"
        r"(?:(?:and|while|then|also|but|so|now|hey|next|meanwhile)\b[,\s]*)*"
        rf"(?=(?P<put>{put})?(?P<can>{_MODAL} )?{one}(?P<on>[\s,:]+|\s+-+\s+)(?:\w+ly,? )?"
        r"(?P<next>I (?:need|want) you|be ready|[\w']+))", re.I)
    pair = re.compile(
        rf"{lead}(?:(?:I |we )?(?:{_PUT_TO}|{_MODAL}) )?{one}(?:\s*(?:,|and|&)\s*{one})*"
        r"(?:,? you)?", re.I)
    out, at = [], 0
    for m in cut.finditer(line):
        after = m["next"].lower()
        if not m.start() or not (
                m["put"] or m["can"] or after in ("you", "please", "can", "could", "should",
                                                  "would", "will", "go", "just", "be ready",
                                                  "stay", "i need you", "i want you")
                or {after, after.removesuffix("s"), after.removesuffix("es")}
                & (_ORDERS | {"get", "make", "bring"})
                or (after.endswith("ies") and after[:-3] + "y" in _ORDERS)
                or (m["on"].strip() and not _NO_ORDER.match(after))):
            continue
        # "Can Asel and Brin set the ropes?" is one thing for the two of them.
        if pair.fullmatch(line[at:m.start()]):
            continue
        out.append(line[at:m.start()])
        at = m.end()
    return [*out, line[at:]]


#: Looking, listening and the like: the hero's own eyes are asked, and nobody there. #2638.
_LOOKS = re.compile(
    r"\b(?:look(?:s|ing)?(?! (?:for|like|as)\b)|peer|stud(?:y|ies)|examin|inspect|search|squint|"
    r"glanc|scan|observ|read|listen|sniff|smell|feel|touch|crouch|kneel|lean|check|"
    r"take a (?:\w+ )?(?:look|peek|sniff)|peek|gaz|star(?=e|ing)|scrutin|watch|eye(?!s)|heft|weigh|"
    r"tast|pok|prod|rap|knock|tap|rub|scratch|trac|press|run (?:my|a) (?:hand|finger|thumb))"
    r"\w*\b", re.I)
#: A question only the one who tells the story can answer.
_TO_THE_TABLE = re.compile(
    r"\b(?:do|can|could|did|would) (?:I|we) (?:\w+ly )?(?:hear|smell|make out|spot|notice|tell|"
    r"feel|recogni[sz]e|see (?:any|some|what|how|if|whether|where|who|the \w+ from|out|through|"
    r"in|into|past|over|under|behind|inside))\w*\b"
    r"|\bwhat (?:else )?(?:do|can|did) (?:I|we) (?:\w+ly )?(?:see|hear|smell|feel|notice|find|"
    r"make out)\b"
    r"|\b(?:does|do) (?:he|she|it|they|(?:the|that|this|any of) [\w ]+?) (?:look|seem|sound|smell|"
    r"appear|feel)\b"
    r"|\bhow (?:does|do|is|are) (?:he|she|it|they|the [\w ]+?) (?:look|seem|react)\w*\b"
    r"|\bwhat (?:does|do) (?:it|they|he|she|(?:the|that|this) [\w ]+?) (?:look|sound|smell|feel)"
    r"\b", re.I)
_YOU = re.compile(r"\b(?:you|your|yours|ya|u|ur|you\w*'\w+)\b", re.I)
_SPEAKS = re.compile(r"\b(?:ask|asks|asking|tell|tells|telling|say|says|saying|call(?: out)?|"
                     r"shout|whisper|speak|talk)\b", re.I)


_NO_LOOK = re.compile(r"\b(?:not|never|don't|without) (?:\w+ )?(?:look|glanc|star|watch)", re.I)
_DO_NOT = re.compile(r"\W*(?:do not|don't|do it|will not|can not)\b", re.I)


def wonders(speech: str, doing: str, here: Collection[str] = ()) -> bool:
    """Is the question in a typed line put to nobody? "I look at the dog. Any marks on it?"

    `here` is who is in the scene. Their name with a comma, or a "you", makes it theirs. #2638.
    """
    speech, doing = (" ".join(x.replace("\u2019", "'").split()) for x in (speech, doing))
    asks = [x for x in re.findall(r"[^.!?]+[.!?]*", speech) if re.search(r"\w", x)]
    if "?" not in speech:       # typed without one
        asks = [f"{x}?" if _ASKS.match(x.strip()) and not _DO_NOT.match(x) else x for x in asks]
        speech = " ".join(asks)
    whole = f"{speech} {doing}"
    names = "|".join(re.escape(w) for n in here for w in n.split() if len(w) > 2)
    if (not any("?" in x for x in asks) or _YOU.search(whole) or _SPEAKS.search(whole)
            or _NO_LOOK.search(whole)
            or (names and re.search(rf"(?:^|,\s*)(?:{names})\s*(?:[,.?!]|$)", whole, re.I))):
        return False
    # "I look round. Who runs this place?" is said aloud. What a look can answer is about the
    # thing looked at: "any marks", "is it locked".
    put = " ".join(x for x in asks if "?" in x)
    return bool(_TO_THE_TABLE.search(put) or (_LOOKS.search(whole.replace(put, " ")) and re.match(
        r"\W*(?:(?:so|and|ok|hmm|well)\W+)*(?:any\b|is|are|what(?:'s|s)?\b|which|does|do|has|"
        r"how (?:many|big|old|deep|high|far|heavy|long(?! (?:before|until|till)))|"
        r"some|was|were|anything|wh?ats?|why|real|"
        r"still|where(?:'s| is| does)|"
        r"who(?:'s|se| is)? (?:in|on|under|behind|there|inside|outside))", put, re.I)))


def to_nobody_named(speech: str, doing: str, here: Collection[str] = ()) -> bool:
    """May it be put to nobody: no "you", no name called, and nobody told or asked? #2638."""
    whole = " ".join(f"{speech} {doing}".replace("\u2019", "'").split())
    names = "|".join(re.escape(w) for n in here for w in n.split() if len(w) > 3) or "(?!)"
    return bool(whole) and not (_YOU.search(whole) or _SPEAKS.search(doing) or re.search(
        rf"^\W*(?:{names})\b(?!')|,\s*(?:{names})\W*$", whole, re.I))


#: "I murmur to ...", "I lean over to ...": whichever verb it is. #2638.
_TOWARD = r"(?:to|at|with|beside)"


#: What somebody does with themselves to get a better look.
_BENDS = re.compile(r"(?:tilt|cock|turn|lift|raise|stoop|bend|crouch|kneel|squat|lean|pause|stop|"
                    r"stand|close|narrow|hold|hush|wait)\w*\b", re.I)


def only_looks(doing: str) -> bool:
    """Is looking all they do? "I look up", and not "I climb up and look"."""
    line = re.sub(r"^\W*(?:I|we)\s+", "", doing, flags=re.I)
    parts = [re.sub(r"^\W*(?:\w+ly\s+)?", "", x) for x in re.split(
        r"\b(?:and|then)\b|,", line, flags=re.I) if re.search(r"\w", x)]
    return any(_LOOKS.match(x) for x in parts) and all(
        _LOOKS.match(x) or _BENDS.match(x) for x in parts)


def about_looking(what: str) -> bool:
    """Is this one of the things a look can be? "search the desk", "watch him"."""
    return bool(_LOOKS.search(what) or re.search(
        r"\b(?:watch|find|spot|notice|track|recogni|work out|sense|hear|see|look for)", what, re.I))


def in_order(speech: str, doing: str) -> str:
    """The typed line put together again: whom it is put to goes before the words. #2638."""
    to = re.match(rf"\W*(?:I |we )?(?:\w+ly )?{_PUT_TO}\b", doing, re.I) or re.search(
        rf"\b{_TOWARD} {_ANYBODY}\W*$", doing, re.I)
    return f"{doing.rstrip(' ,:.')}. {speech}" if to and speech else f"{speech} {doing}"


#: How somebody turns to a friend. "I point at Asel" is about them, not to them.
_TURNS_TO = (r"(?:whisper|murmur|mutter|mumble|hiss|say|ask|tell|lean|nudg|kick|elbow|tug|pok|prod|"
             r"glanc|look|turn|sidl|catch|pull|grab|call|shout|wink|smil|grin|nod|sign|mouth|"
             r"tap|pat|whistl|shoot|give|cough|breath|aside|under|quietly|softly)\w*")
_GROUP = (r"(?:(?:my|our|the) (?:\w+ )?(?:friends|companions|comrades|party|group|team|crew|"
          r"others|lot|two|gang))")
_HAIL = r"^\W*(?:(?:hey|psst|ok|okay|so|oi|um|uh|well|yo|right|alright|now|and|but)\b\W*)*"
#: "Asel is good at this", "Asel and I": talk about them, to somebody else.
_ABOUT = re.compile(r"[\s']*(?:and|or|here|is|isn't|says?|said|told|has|had|was|will|does|thinks?|"
                    r"wants?|needs?|knows?|can|could|would|likes?|'s|'ll)\b", re.I)


def aside(speech: str, doing: str, party: Mapping[int, Collection[str]],
          here: Collection[str] = ()) -> Asked | None:
    """A line for the party's own ears that asks for no deed, or `None`. #2638.

    Three plain signs: they turn to a companion as they say it, they call one by name, or
    they say it is for the group. One of those spoken to answers it.
    """
    speech, doing = (" ".join(x.replace("\u2019", "'").split()) for x in (speech, doing))
    called = {w.lower(): {s for s, ws in party.items() if w.lower() in {x.lower() for x in ws}}
              for ws in party.values() for w in ws if len(w) > 2}
    if not speech or not called:
        return None
    one = "|".join(re.escape(w) for w in sorted(called, key=len, reverse=True))
    folk = "|".join(re.escape(w) for n in here for w in n.split() if len(w) > 3) or "(?!)"
    if re.search(rf"^\W*(?:{folk})\s*[,.!?:]|,\s*(?:{folk})\W*$", speech, re.I):
        return None

    def put(who: str) -> Asked:
        slots = {s for w, ss in called.items() if re.search(rf"\b{re.escape(w)}", who, re.I)
                 for s in ss}
        return Asked(tuple(sorted(slots or set(party))), speech.strip(" ,.!?"), True)

    if doing and (to := re.search(
            rf"\b(?P<how>{_TURNS_TO})\b[^.!?]{{0,30}}?\b(?P<who>(?:{one})(?:'?s)?|{_GROUP}|"
            rf"{_ANYBODY})\b(?P<then>.*)", doing, re.I)) and not re.search(
            r"\bfrom $", doing[:to.start("who")], re.I):
        away = re.search(rf"\b(?:to|ask|tell)\b.*\b(?:{folk}|the (?!{one}|party|group)\w+)",
                         to["then"], re.I)
        theirs = re.match(r"(?:any|some)(?:one|body)|you\b|.*\bof (?:you|them)\b", to["who"], re.I)
        of_them = re.match(r"look|glanc", to["how"], re.I) and re.search(
            r"\b(?:he|she|they)\b", speech, re.I) and not _YOU.search(speech)
        if not (away or theirs or of_them):
            return put(to["who"])
    if (name := re.match(rf"{_HAIL}(?P<who>{one})\b(?P<then>.*)", speech, re.I)) and not (
            _ABOUT.match(name["then"]) or re.search(r"^[^.!?]*\band I\b", name["then"])) and (
            re.match(r"\s*(?:[,.!?:\u2026-]|$)", name["then"]) or _YOU.search(name["then"])):
        return put(name["who"])
    if name := re.search(rf",\s*(?P<who>{one})\W*$", speech, re.I):
        return put(name["who"])
    if re.match(rf"{_HAIL}(?:guys|friends|lads|folks|team|gang|huddle)\b", speech, re.I) or (
            re.search(rf"\b(?:to|ask|asking|tell|telling|for|between) {_GROUP}"
                      r"(?:\s+if\b|\W*$|\s*[:,])", speech, re.I)):
        return put("")
    return None


def asked_of(line: str, party: Mapping[int, Collection[str]], *,
             crowd: bool = False) -> Asked | None:
    """The first request in a line, or `None`. See `requests`."""
    return next(iter(requests(line, party, crowd=crowd)), None)


def requests(line: str, party: Mapping[int, Collection[str]], *,
             crowd: bool = False) -> list[Asked]:
    """What a line asks of which companions, in order. By rule, no model. #2373.

    After the first, only what is put to somebody else, and by name. #2380.

    `party` is what each companion may be called: a name, a class, an ancestry. With
    nobody named ("can somebody scout ahead?") it is all of them. `crowd`: people who are
    not the party can hear it too, so a question put to anybody is a question to them.
    """
    line = re.sub(r"[)\]]\s*(?=\S)", ". ", line.replace("\u2019", "'"))
    # 'I whisper to Asel, "can you ...?"': whom it is put to, and then the words. #2638.
    line = re.sub(r"[,:]\s*[\"\u201c]", ". ", line)
    line = " ".join(_SHORT.get(w.lower(), w) for w in
                    re.sub(r"[()\[\]*\"\u201c\u201d]", " ", line).split())
    party = {s: {w for x in words for w in (x, _LIKE_THEM.get(x.lower(), x))}
             for s, words in party.items()}
    called = {w.lower(): {s for s, words in party.items()
                          if w.lower() in {x.lower() for x in words}}
              for words in party.values() for w in words if len(w) > 2}
    if not line or not called:
        return []
    names = "|".join(re.escape(w) for w in sorted(called, key=len, reverse=True))
    one = rf"(?:(?:the|our|my) )?(?:{names})\b(?: friend| lad| lass)?(?!')"
    group = rf"(?P<who>{one}(?:\s*(?:,|and|or|&|, and|, or|,? you and)\s*{one})*|{_ANYBODY}\b)"
    lead = (r"^(?:(?:ok|okay|so|and|now|well|first|then|hey|maybe|perhaps|alright|please|"
            r"psst|oi|hmm|guys|folks|team|party|also|next|meanwhile|right|then|while)\b[,\s]*)*")
    asks = (
        rf"{lead}{group}[\s,.:!?-]+(?:{_MODAL} (?:you|{_ANYBODY})|you {_MODAL}|please|"
        rf"I(?:'d| would)? (?:need|want|like) you to|"
        rf"try(?: to)?|why don't you)\s+{_PLEASE}(?P<deed>.+)",
        rf"{lead}{_MODAL} (?:you|{_ANYBODY})\s+{_PLEASE}(?P<deed>.+?)(?:,\s*|\s+(?!the ))"
        rf"{group}[.!?]*$",
        rf"{lead}{_MODAL} you,\s*{group},?\s+{_PLEASE}(?P<deed>.+)",
        rf"\b{_MODAL} {group}\s+{_PLEASE}(?P<deed>.+)",
        rf"\b(?:is|are) {group} able to\s+{_PLEASE}(?P<deed>.+)",
        rf"\b(?:do|does) {group} (?:(?:know how|want|feel able) to\s+)?{_PLEASE}(?P<deed>.+)",
        rf"{lead}(?:which of )?{group} (?=.*\?)(?P<deed>knows? (?!how to).+)",
        rf"{lead}{group} (?:know how|able|willing) to\s+{_PLEASE}(?P<deed>.+)",
        rf"{lead}{group} (?:is |are |any )?(?:good|better) (?P<deed>(?:at|with) .+)",
        rf"\b(?:I|we)\s?(?:\w+ly )?{_PUT_TO} {group}(?: if (?:he|she|they) {_MODAL})?\s+"
        rf"{_PLEASE}(?P<deed>.+)",
        rf"\b(?:ask|wonder|see) (?:if|whether) {group} {_MODAL}\s+{_PLEASE}(?P<deed>.+)",
        rf"{lead}{_PUT_TO} {group}\s+{_PLEASE}(?P<deed>.+)",
        rf"{lead}(?:how about|what about|what if|why (?:doesn't|don't)|suppose)?\s*{group}\s+"
        rf"(?:{_MODAL}\s+)?(?:be the one to\s+)?{_PLEASE}(?P<deed>.+)",
        rf"{lead}{group}[\s,.:!?-]+(?:{_ANYBODY}\s+)?{_PLEASE}(?P<deed>.+)",
        rf"{lead}(?P<deed>[^,]+(?:,[^,]+)*),\s*{group}[.!?]*$",
        rf"{lead}(?P<who>who|which) (?:here |of you |of us |else )*{_MODAL}\s+{_PLEASE}"
        r"(?P<deed>.+)",
        rf"{lead}(?P<who>who)(?:'s| is|s) (?:the )?(?:best|good|better)(?: at| with)? "
        r"(?P<deed>.+)",
    )
    parts = [p for whole in re.findall(r"[^.!?\n]+[.!?]*", line)
             for p in _each(whole, one, lead)]
    #: Two of them, each spoken to at the start of a part: then each has one.
    several = len({m[1].lower() for p in parts
                   if (m := re.match(rf"\s*{lead}({one})[\s,:]+\w", p, re.I))}) > 1
    turned = ""
    out: list[Asked] = []
    n = -1
    while (n := n + 1) < len(parts):
        part = parts[n]
        said = part.strip()
        # "I turn to Asel." and then "Can you make sense of it?", or a name by itself.
        if len(parts) > n + 1 and (to := re.fullmatch(
                rf"(?:{lead}|(?:I )?{_PUT_TO} |(?:I |we )?(?:\w+ ){{0,5}}?{_TOWARD} ){group}"
                r"[\s.,!?]*", said, re.I)):
            turned = to["who"]
            continue
        if turned:
            if said.endswith("?") and _OURS.match(turned) and not re.search(
                    rf"\b(?:{names})\b", turned, re.I) and not re.match(
                    rf"{_MODAL} |who |which ", said, re.I):
                # Any question at all, once it is put to the party and to nobody else. #2638.
                out.append(Asked(tuple(sorted(party)), said.strip(" ,.!?"),
                                 _ONE_OF_OURS.match(turned) is not None))
                turned = ""
                continue
            said = f"{turned}, {said}"
        # Spoken to first, and asked in the sentence after.
        spoken = re.match(rf"{lead}{group}(?=[\s,.:!?-])", said, re.I)
        after = parts[n + 1].strip() if len(parts) > n + 1 else ""
        on = re.match(r"[\w']+", after)
        turned = spoken["who"] if spoken and on and (
            re.match(rf"{_MODAL} you\b", after, re.I) or on[0].lower() in _ORDERS
            or (_ASKS_THEM.match(after) and not _CHAT.match(after))) else ""
        for kind, ask in enumerate(asks):
            found = re.search(ask, said, re.I)
            if not found:
                continue
            deed, who = found["deed"].strip(" ,.!?"), found["who"].lower()
            deed = re.sub(r"^you(?:'re| are)? (?=\w)", "", _MEANWHILE.sub("", deed))
            named = re.findall(rf"\b(?:{names})\b", who)
            verb = re.match(r"[\w']+", deed)
            first = verb[0].lower() if verb else ""
            # "Asel picks the lock" is an order. "Asel told me" is only talk.
            loose, raw = kind >= 12, found["deed"]
            by_name = loose and bool(named)
            about = by_name and bool(_ON_THIS.match(raw)) and said.endswith("?")
            called_on = said[:found.start("deed")].strip()[-1:] in ",.:-"
            to_them = about or (by_name and not _CHAT.match(raw) and bool(
                _KNOWS.match(deed) or _ASKS_THEM.match(deed)
                or (_TO_YOU.match(raw) and (said.endswith("?") or called_on))))
            bare = {first, first.removesuffix("s"), first.removesuffix("es"),
                    first.removesuffix("ing"), first.removesuffix("er"),
                    # "Asel, make an offer", and not "Asel makes me laugh".
                    "break" if first in ("get", "make", "take", "bring", "put", "set",
                                         "offer", "keep", "use") else "",
                    first.removesuffix("ies") + "y"}
            # "I ask Asel to stay close to him": nothing to try, and still for them to do.
            sent = crowd and kind in (9, 11) and re.search(
                r"\bto\s+$", said[:found.start("deed")], re.I)
            order = bool(named) and called_on and not (
                _NO_ORDER.match(raw) or said.endswith("?") or _NO_DEED.match(deed))
            part = several and bool(named) and bool(order or _THEIR_PART.match(deed))
            if (not first or (kind != 9 and _WHICH_ONE.match(deed))
                    or (_NO_DEED.match(deed) and not about and not sent and not part)
                    or (_FOR_ME.search(_AS_WE_TALK.sub("", deed)) and not part)
                    or (loose and not part and not order and not to_them and not bare & _ORDERS
                        and not skill_named(deed) and not re.search(
                        r"\btr(?:y|ies|ying)(?: to)?\s+$", said[:found.start("deed")], re.I))
                    or (not named and crowd and _FOR_THE_ROOM.match(deed)
                        and not _OURS.match(who))):
                continue
            slots = {s for w in named for s in called[w]} if named else set(party)
            ours = _ONE_OF_OURS.match(who)
            if slots.isdisjoint(s for a in out for s in a.who):
                out.append(Asked(tuple(sorted(slots)), deed,
                                 ours is not None and not (crowd and ours["you"])))
            break
    return out
